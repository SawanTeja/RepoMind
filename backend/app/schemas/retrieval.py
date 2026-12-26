"""Pydantic schemas for the retrieval debug/search endpoint."""

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class RetrievalSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000)
    mode: Literal["hybrid", "semantic", "keyword"] = "hybrid"
    top_k: int = Field(default=8, ge=1, le=25)
    candidate_k: int = Field(default=20, ge=1, le=50)
    use_reranker: bool = True
    language: str | None = None
    file_path_prefix: str | None = None


class RetrievedChunkResponse(BaseModel):
    chunk_id: uuid.UUID
    file_path: str
    language: str
    symbol_name: str | None = None
    symbol_type: str
    parent_symbol: str | None = None
    start_line: int
    end_line: int
    content: str
    semantic_score: float | None = None
    semantic_rank: int | None = None
    keyword_score: float | None = None
    keyword_rank: int | None = None
    rrf_score: float
    rerank_score: float | None = None
    final_score: float


class RetrievalSearchResponse(BaseModel):
    repository_id: uuid.UUID
    query: str
    mode: Literal["hybrid", "semantic", "keyword"]
    reranked: bool
    semantic_candidates: int
    keyword_candidates: int
    fused_candidates: int
    latency_ms: float
    results: list[RetrievedChunkResponse]
