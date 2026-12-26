"""Dense semantic retrieval backed by Qdrant and BGE embeddings."""

import logging
import uuid

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import CodeChunk
from app.db.qdrant import get_qdrant_client
from app.ingestion.embeddings import EmbeddingService, get_embedding_service
from app.retrieval.models import RetrievedChunk

logger = logging.getLogger(__name__)


class SemanticRetriever:
    """Retrieves semantically similar code chunks from Qdrant scoped to a repository."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        embedding_service: EmbeddingService | None = None,
        qdrant_client: QdrantClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.embedding_service = embedding_service or get_embedding_service()
        self.qdrant = qdrant_client or get_qdrant_client()

    def search(
        self,
        db: Session,
        repository_id: uuid.UUID,
        query: str,
        *,
        top_k: int = 20,
        language: str | None = None,
        file_path_prefix: str | None = None,
    ) -> list[RetrievedChunk]:
        """Run dense vector search in Qdrant and hydrate full chunks from PostgreSQL."""
        cleaned = query.strip()
        if not cleaned or top_k <= 0:
            return []

        collection = self.settings.qdrant_collection
        if not self.qdrant.collection_exists(collection):
            logger.warning("Qdrant collection '%s' does not exist yet.", collection)
            return []

        query_vector = self.embedding_service.embed_query(cleaned)
        conditions: list[qmodels.Condition] = [
            qmodels.FieldCondition(
                key="repository_id",
                match=qmodels.MatchValue(value=str(repository_id)),
            )
        ]
        if language:
            conditions.append(
                qmodels.FieldCondition(
                    key="language",
                    match=qmodels.MatchValue(value=language.lower()),
                )
            )

        fetch_limit = top_k * 3 if file_path_prefix else top_k
        response = self.qdrant.query_points(
            collection_name=collection,
            query=query_vector,
            query_filter=qmodels.Filter(must=conditions),
            limit=fetch_limit,
            with_payload=True,
        )

        matched_ids: list[tuple[uuid.UUID, float]] = []
        for point in response.points:
            payload = point.payload or {}
            if file_path_prefix:
                path_val = str(payload.get("file_path", ""))
                if not path_val.startswith(file_path_prefix):
                    continue
            try:
                chunk_uuid = uuid.UUID(str(point.id))
            except ValueError:
                continue
            matched_ids.append((chunk_uuid, float(point.score)))
            if len(matched_ids) >= top_k:
                break

        if not matched_ids:
            return []

        chunk_ids = [cid for cid, _ in matched_ids]
        rows = db.scalars(
            select(CodeChunk).where(
                CodeChunk.id.in_(chunk_ids),
                CodeChunk.repository_id == repository_id,
            )
        ).all()
        by_id = {row.id: row for row in rows}

        results: list[RetrievedChunk] = []
        rank = 1
        for chunk_id, score in matched_ids:
            db_chunk = by_id.get(chunk_id)
            if db_chunk is None:
                continue
            results.append(
                RetrievedChunk.from_db_chunk(
                    db_chunk,
                    semantic_score=score,
                    semantic_rank=rank,
                    final_score=score,
                )
            )
            rank += 1
        return results
