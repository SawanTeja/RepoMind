"""Reciprocal Rank Fusion (RRF) combining semantic and keyword candidate lists."""

import uuid
from dataclasses import replace

from app.retrieval.models import RetrievedChunk


def reciprocal_rank_fusion(
    semantic_results: list[RetrievedChunk],
    keyword_results: list[RetrievedChunk],
    *,
    k: int = 60,
    semantic_weight: float = 1.0,
    keyword_weight: float = 1.0,
    limit: int = 20,
) -> list[RetrievedChunk]:
    """Merge and deduplicate semantic and keyword rankings via Reciprocal Rank Fusion."""
    merged: dict[uuid.UUID, RetrievedChunk] = {}

    for idx, item in enumerate(semantic_results, start=1):
        rank = item.semantic_rank or idx
        contribution = semantic_weight / (k + rank)
        merged[item.chunk_id] = replace(
            item,
            semantic_rank=rank,
            rrf_score=contribution,
            final_score=contribution,
        )

    for idx, item in enumerate(keyword_results, start=1):
        rank = item.keyword_rank or idx
        contribution = keyword_weight / (k + rank)
        existing = merged.get(item.chunk_id)
        if existing is None:
            merged[item.chunk_id] = replace(
                item,
                keyword_rank=rank,
                rrf_score=contribution,
                final_score=contribution,
            )
        else:
            combined = existing.rrf_score + contribution
            merged[item.chunk_id] = replace(
                existing,
                keyword_score=item.keyword_score,
                keyword_rank=rank,
                rrf_score=combined,
                final_score=combined,
            )

    ranked = sorted(
        merged.values(),
        key=lambda c: (
            c.rrf_score,
            c.semantic_score if c.semantic_score is not None else -1.0,
            c.keyword_score if c.keyword_score is not None else -1.0,
            c.file_path,
            c.start_line,
        ),
        reverse=True,
    )
    return ranked[:limit]
