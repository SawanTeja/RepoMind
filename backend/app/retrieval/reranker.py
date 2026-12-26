"""BGE cross-encoder reranker (ONNX via fastembed) and deterministic test reranker."""

import logging
import threading
from abc import ABC, abstractmethod
from dataclasses import replace
from functools import lru_cache

from fastembed.rerank.cross_encoder import TextCrossEncoder

from app.core.config import Settings, get_settings
from app.ingestion.parser import split_code_identifiers
from app.retrieval.models import RetrievedChunk

logger = logging.getLogger(__name__)


class BaseReranker(ABC):
    """Abstract cross-encoder reranker interface."""

    model_name: str

    @abstractmethod
    def score_pairs(self, query: str, documents: list[str]) -> list[float]:
        """Score relevance of each document against query (aligned 1:1 with documents)."""

    def rerank(
        self,
        query: str,
        candidates: list[RetrievedChunk],
        *,
        top_k: int = 8,
        min_score: float | None = None,
    ) -> list[RetrievedChunk]:
        """Rescore candidate chunks, filter by optional score floor, and sort descending."""
        if not candidates or top_k <= 0:
            return []

        docs = [chunk.format_for_reranker() for chunk in candidates]
        scores = self.score_pairs(query, docs)

        scored: list[RetrievedChunk] = []
        for chunk, raw_score in zip(candidates, scores, strict=True):
            score_val = float(raw_score)
            if min_score is not None and score_val < min_score:
                continue
            scored.append(
                replace(
                    chunk,
                    rerank_score=score_val,
                    final_score=score_val,
                )
            )

        scored.sort(
            key=lambda c: (
                c.rerank_score if c.rerank_score is not None else float("-inf"),
                c.rrf_score,
            ),
            reverse=True,
        )
        return scored[:top_k]


class BGEReranker(BaseReranker):
    """ONNX-backed BGE cross-encoder reranker using fastembed."""

    def __init__(
        self,
        *,
        model_name: str = "BAAI/bge-reranker-base",
        cache_dir: str | None = None,
        batch_size: int = 16,
    ) -> None:
        self.model_name = model_name
        self._cache_dir = cache_dir
        self._batch_size = batch_size
        self._model: TextCrossEncoder | None = None
        self._lock = threading.Lock()

    def _get_model(self) -> TextCrossEncoder:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    logger.info("Loading BGE reranker model '%s'", self.model_name)
                    self._model = TextCrossEncoder(
                        model_name=self.model_name,
                        cache_dir=self._cache_dir,
                    )
        return self._model

    def score_pairs(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        model = self._get_model()
        scores = list(model.rerank(query=query, documents=documents, batch_size=self._batch_size))
        return [float(s) for s in scores]


class LexicalOverlapReranker(BaseReranker):
    """Deterministic lexical overlap reranker for fast, offline unit tests."""

    def __init__(self) -> None:
        self.model_name = "lexical-overlap-test-reranker"

    def score_pairs(self, query: str, documents: list[str]) -> list[float]:
        query_terms = set(split_code_identifiers(query).split())
        if not query_terms:
            return [0.0 for _ in documents]

        scores: list[float] = []
        for doc in documents:
            doc_terms = set(split_code_identifiers(doc).split())
            overlap = len(query_terms & doc_terms)
            scores.append(overlap / len(query_terms))
        return scores


@lru_cache(maxsize=1)
def get_reranker() -> BaseReranker:
    """Return cached runtime BGEReranker configured from settings."""
    settings: Settings = get_settings()
    settings.model_cache_path.mkdir(parents=True, exist_ok=True)
    return BGEReranker(
        model_name=settings.reranker_model,
        cache_dir=str(settings.model_cache_path),
    )
