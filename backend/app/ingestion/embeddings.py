"""BGE embedding service (ONNX via fastembed) and deterministic test embedder."""

import hashlib
import logging
import math
import re
import threading
from abc import ABC, abstractmethod
from functools import lru_cache

from fastembed import TextEmbedding

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_BGE_EN_V15_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


class EmbeddingService(ABC):
    """Abstract embedding interface shared by ingestion and semantic retrieval."""

    model_name: str
    dimension: int

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of document/code passages."""

    @abstractmethod
    def embed_query(self, query: str) -> list[float]:
        """Embed a single retrieval query."""


class BGEEmbeddingService(EmbeddingService):
    """ONNX-backed BGE embedding provider using Qdrant's fastembed runtime."""

    def __init__(
        self,
        *,
        model_name: str = "BAAI/bge-small-en-v1.5",
        dimension: int = 384,
        cache_dir: str | None = None,
        batch_size: int = 32,
    ) -> None:
        self.model_name = model_name
        self.dimension = dimension
        self._cache_dir = cache_dir
        self._batch_size = batch_size
        self._model: TextEmbedding | None = None
        self._lock = threading.Lock()

    def _get_model(self) -> TextEmbedding:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    logger.info("Loading BGE embedding model '%s'", self.model_name)
                    self._model = TextEmbedding(
                        model_name=self.model_name,
                        cache_dir=self._cache_dir,
                    )
        return self._model

    def _format_query(self, query: str) -> str:
        lower = self.model_name.lower()
        if "bge-" in lower and "-en" in lower and not query.startswith(_BGE_EN_V15_QUERY_PREFIX):
            return f"{_BGE_EN_V15_QUERY_PREFIX}{query}"
        return query

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._get_model()
        vectors = list(model.embed(texts, batch_size=self._batch_size))
        return [vec.tolist() for vec in vectors]

    def embed_query(self, query: str) -> list[float]:
        model = self._get_model()
        formatted = self._format_query(query)
        vectors = list(model.embed([formatted], batch_size=1))
        return vectors[0].tolist()


class HashEmbeddingService(EmbeddingService):
    """Lightweight deterministic bag-of-tokens hash embedder for fast offline tests."""

    def __init__(self, *, dimension: int = 384) -> None:
        self.model_name = "hash-test-embedder"
        self.dimension = dimension

    def _encode_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dimension
        tokens = _TOKEN_RE.findall(text.lower()) or ["empty"]
        for tok in tokens:
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._encode_one(t) for t in texts]

    def embed_query(self, query: str) -> list[float]:
        return self._encode_one(query)


@lru_cache(maxsize=1)
def get_embedding_service() -> EmbeddingService:
    """Return cached runtime EmbeddingService configured from settings."""
    settings: Settings = get_settings()
    settings.model_cache_path.mkdir(parents=True, exist_ok=True)
    return BGEEmbeddingService(
        model_name=settings.embedding_model,
        dimension=settings.embedding_dimension,
        cache_dir=str(settings.model_cache_path),
    )
