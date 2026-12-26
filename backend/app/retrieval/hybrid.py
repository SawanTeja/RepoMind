"""Unified HybridRetriever combining semantic search, Postgres FTS, RRF, and BGE reranking."""

import time
import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.orm import Session

from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.keyword import KeywordRetriever
from app.retrieval.models import RetrievedChunk
from app.retrieval.reranker import BaseReranker, get_reranker
from app.retrieval.semantic import SemanticRetriever

RetrievalMode = Literal["hybrid", "semantic", "keyword"]


@dataclass(frozen=True)
class RetrievalResult:
    """Output bundle from a retrieval query with per-stage counts and latency."""

    query: str
    mode: RetrievalMode
    reranked: bool
    semantic_candidates: int
    keyword_candidates: int
    fused_candidates: int
    latency_ms: float
    chunks: list[RetrievedChunk]


class HybridRetriever:
    """Facade orchestrating dense vector search, Postgres FTS, RRF fusion, and BGE reranking."""

    def __init__(
        self,
        *,
        semantic_retriever: SemanticRetriever | None = None,
        keyword_retriever: KeywordRetriever | None = None,
        reranker: BaseReranker | None = None,
    ) -> None:
        self.semantic = semantic_retriever or SemanticRetriever()
        self.keyword = keyword_retriever or KeywordRetriever()
        self.reranker = reranker or get_reranker()

    def retrieve(
        self,
        db: Session,
        repository_id: uuid.UUID,
        query: str,
        *,
        mode: RetrievalMode = "hybrid",
        top_k: int = 8,
        candidate_k: int = 20,
        use_reranker: bool = True,
        min_rerank_score: float | None = None,
        language: str | None = None,
        file_path_prefix: str | None = None,
    ) -> RetrievalResult:
        """Retrieve and optionally rerank code chunks for a repository query."""
        started = time.perf_counter()
        cleaned = query.strip()
        if not cleaned or top_k <= 0:
            return RetrievalResult(
                query=cleaned,
                mode=mode,
                reranked=False,
                semantic_candidates=0,
                keyword_candidates=0,
                fused_candidates=0,
                latency_ms=0.0,
                chunks=[],
            )

        effective_candidate_k = max(candidate_k, top_k)
        semantic_hits: list[RetrievedChunk] = []
        keyword_hits: list[RetrievedChunk] = []

        if mode in {"hybrid", "semantic"}:
            semantic_hits = self.semantic.search(
                db,
                repository_id,
                cleaned,
                top_k=effective_candidate_k,
                language=language,
                file_path_prefix=file_path_prefix,
            )

        if mode in {"hybrid", "keyword"}:
            keyword_hits = self.keyword.search(
                db,
                repository_id,
                cleaned,
                top_k=effective_candidate_k,
                language=language,
                file_path_prefix=file_path_prefix,
            )

        if mode == "hybrid":
            candidates = reciprocal_rank_fusion(
                semantic_hits,
                keyword_hits,
                k=60,
                limit=effective_candidate_k,
            )
        elif mode == "semantic":
            candidates = semantic_hits
        else:
            candidates = keyword_hits

        did_rerank = False
        if use_reranker and candidates:
            final_chunks = self.reranker.rerank(
                cleaned,
                candidates,
                top_k=top_k,
                min_score=min_rerank_score,
            )
            did_rerank = True
        else:
            final_chunks = candidates[:top_k]

        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return RetrievalResult(
            query=cleaned,
            mode=mode,
            reranked=did_rerank,
            semantic_candidates=len(semantic_hits),
            keyword_candidates=len(keyword_hits),
            fused_candidates=len(candidates),
            latency_ms=latency_ms,
            chunks=final_chunks,
        )


def get_hybrid_retriever() -> HybridRetriever:
    """FastAPI dependency returning a HybridRetriever wired to configured services."""
    return HybridRetriever()
