"""Qdrant client management, collection bootstrap, and health probe."""

import logging
from functools import lru_cache

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from app.core.config import Settings, get_settings
from app.core.exceptions import ConfigurationError

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_qdrant_client() -> QdrantClient:
    """Create and cache a Qdrant client."""
    settings = get_settings()
    return QdrantClient(url=settings.qdrant_url, timeout=10.0)


def ensure_qdrant_collection(
    client: QdrantClient | None = None,
    settings: Settings | None = None,
) -> None:
    """Ensure the chunk vector collection and payload indexes exist with matching dimensions."""
    cfg = settings or get_settings()
    qdrant = client or get_qdrant_client()
    collection_name = cfg.qdrant_collection
    expected_dim = cfg.embedding_dimension

    if not qdrant.collection_exists(collection_name):
        logger.info(
            "Creating Qdrant collection '%s' (dim=%d, distance=COSINE)",
            collection_name,
            expected_dim,
        )
        qdrant.create_collection(
            collection_name=collection_name,
            vectors_config=qmodels.VectorParams(
                size=expected_dim,
                distance=qmodels.Distance.COSINE,
            ),
        )
    else:
        info = qdrant.get_collection(collection_name)
        vectors_cfg = info.config.params.vectors
        if isinstance(vectors_cfg, qmodels.VectorParams) and vectors_cfg.size != expected_dim:
            raise ConfigurationError(
                f"Qdrant collection '{collection_name}' has vector size {vectors_cfg.size}, "
                f"but EMBEDDING_DIMENSION is configured as {expected_dim}."
            )

    for field_name in ("repository_id", "file_id", "language"):
        qdrant.create_payload_index(
            collection_name=collection_name,
            field_name=field_name,
            field_schema=qmodels.PayloadSchemaType.KEYWORD,
        )


def check_qdrant_health() -> tuple[bool, str | None]:
    """Verify Qdrant API reachability."""
    try:
        client = get_qdrant_client()
        client.get_collections()
        return True, None
    except Exception as exc:
        return False, str(exc)
