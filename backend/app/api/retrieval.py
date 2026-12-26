"""Retrieval API endpoint for hybrid/semantic/keyword codebase search and inspection."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.db.models import Repository
from app.db.session import get_db
from app.retrieval import HybridRetriever, get_hybrid_retriever
from app.schemas.retrieval import (
    RetrievalSearchRequest,
    RetrievalSearchResponse,
    RetrievedChunkResponse,
)

router = APIRouter(prefix="/api/repos", tags=["retrieval"])


@router.post("/{repo_id}/search", response_model=RetrievalSearchResponse)
def search_repository(
    repo_id: uuid.UUID,
    payload: RetrievalSearchRequest,
    db: Session = Depends(get_db),
    retriever: HybridRetriever = Depends(get_hybrid_retriever),
) -> RetrievalSearchResponse:
    """Run hybrid (Qdrant + PostgreSQL FTS + RRF) and BGE-reranked search on a repository."""
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise NotFoundError(f"Repository '{repo_id}' not found.")

    result = retriever.retrieve(
        db,
        repo.id,
        payload.query,
        mode=payload.mode,
        top_k=payload.top_k,
        candidate_k=payload.candidate_k,
        use_reranker=payload.use_reranker,
        language=payload.language,
        file_path_prefix=payload.file_path_prefix,
    )

    return RetrievalSearchResponse(
        repository_id=repo.id,
        query=result.query,
        mode=result.mode,
        reranked=result.reranked,
        semantic_candidates=result.semantic_candidates,
        keyword_candidates=result.keyword_candidates,
        fused_candidates=result.fused_candidates,
        latency_ms=result.latency_ms,
        results=[
            RetrievedChunkResponse(
                chunk_id=c.chunk_id,
                file_path=c.file_path,
                language=c.language,
                symbol_name=c.symbol_name,
                symbol_type=c.symbol_type,
                parent_symbol=c.parent_symbol,
                start_line=c.start_line,
                end_line=c.end_line,
                content=c.content,
                semantic_score=c.semantic_score,
                semantic_rank=c.semantic_rank,
                keyword_score=c.keyword_score,
                keyword_rank=c.keyword_rank,
                rrf_score=c.rrf_score,
                rerank_score=c.rerank_score,
                final_score=c.final_score,
            )
            for c in result.chunks
        ],
    )
