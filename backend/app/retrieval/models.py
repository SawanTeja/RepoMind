"""Shared retrieval data structures with provenance scores across hybrid stages."""

import uuid
from dataclasses import dataclass

from app.db.models import CodeChunk


@dataclass
class RetrievedChunk:
    """A retrieved code chunk annotated with per-stage ranking signals."""

    chunk_id: uuid.UUID
    repository_id: uuid.UUID
    file_path: str
    language: str
    symbol_name: str | None
    symbol_type: str
    parent_symbol: str | None
    start_line: int
    end_line: int
    content: str
    semantic_score: float | None = None
    semantic_rank: int | None = None
    keyword_score: float | None = None
    keyword_rank: int | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    final_score: float = 0.0

    @classmethod
    def from_db_chunk(
        cls,
        chunk: CodeChunk,
        *,
        semantic_score: float | None = None,
        semantic_rank: int | None = None,
        keyword_score: float | None = None,
        keyword_rank: int | None = None,
        rrf_score: float = 0.0,
        rerank_score: float | None = None,
        final_score: float = 0.0,
    ) -> "RetrievedChunk":
        return cls(
            chunk_id=chunk.id,
            repository_id=chunk.repository_id,
            file_path=chunk.file_path,
            language=chunk.language,
            symbol_name=chunk.symbol_name,
            symbol_type=chunk.symbol_type,
            parent_symbol=chunk.parent_symbol,
            start_line=chunk.start_line,
            end_line=chunk.end_line,
            content=chunk.content,
            semantic_score=semantic_score,
            semantic_rank=semantic_rank,
            keyword_score=keyword_score,
            keyword_rank=keyword_rank,
            rrf_score=rrf_score,
            rerank_score=rerank_score,
            final_score=final_score,
        )

    def format_for_reranker(self, max_content_chars: int = 2200) -> str:
        """Build a concise metadata-prefixed snippet for cross-encoder reranking."""
        header = [f"File: {self.file_path}", f"Language: {self.language}"]
        if self.symbol_name:
            qualified = (
                f"{self.parent_symbol}.{self.symbol_name}"
                if self.parent_symbol
                else self.symbol_name
            )
            header.append(f"Symbol: {qualified} ({self.symbol_type})")
        header.append(f"Lines: {self.start_line}-{self.end_line}")
        body = self.content[:max_content_chars]
        return "\n".join(header) + "\n\n" + body
