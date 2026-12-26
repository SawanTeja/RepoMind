"""PostgreSQL full-text keyword retrieval over normalized code chunks."""

import re
import uuid

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.db.models import CodeChunk
from app.ingestion.parser import split_code_identifiers
from app.retrieval.models import RetrievedChunk

_RAW_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")

# Common natural-language question words stripped so code keyword search focuses on signal terms.
_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "code",
        "codebase",
        "could",
        "describe",
        "do",
        "does",
        "explain",
        "file",
        "files",
        "for",
        "from",
        "how",
        "i",
        "in",
        "is",
        "it",
        "its",
        "me",
        "of",
        "on",
        "or",
        "project",
        "repo",
        "repository",
        "show",
        "tell",
        "that",
        "the",
        "their",
        "there",
        "these",
        "this",
        "to",
        "using",
        "was",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
        "work",
        "works",
        "would",
    }
)


def extract_fts_terms(query: str, *, max_terms: int = 24) -> list[str]:
    """Extract safe, deduplicated keyword tokens (exact identifiers + camel/snake sub-tokens)."""
    raw_tokens = [tok.lower() for tok in _RAW_TOKEN_RE.findall(query)]
    expanded_tokens = split_code_identifiers(query).split()

    ordered: list[str] = []
    seen: set[str] = set()
    for tok in [*raw_tokens, *expanded_tokens]:
        cleaned = re.sub(r"[^a-z0-9_]", "", tok)
        if not cleaned or len(cleaned) < 2:
            continue
        if cleaned in _STOPWORDS:
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
        if len(ordered) >= max_terms:
            break

    # Fallback if query consisted entirely of stopwords/short tokens.
    if not ordered:
        for tok in raw_tokens:
            cleaned = re.sub(r"[^a-z0-9_]", "", tok)
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                ordered.append(cleaned)
            if len(ordered) >= max_terms:
                break

    return ordered


def build_or_tsquery_expression(terms: list[str]) -> str:
    """Join sanitized alphanumeric terms into a safe PostgreSQL OR tsquery string."""
    return " | ".join(terms)


class KeywordRetriever:
    """Retrieves exact/lexical code matches using PostgreSQL TSVECTOR + GIN index."""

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
        """Search PostgreSQL code_chunks.search_vector ranked with ts_rank_cd."""
        cleaned = query.strip()
        if not cleaned or top_k <= 0:
            return []

        terms = extract_fts_terms(cleaned)
        if not terms:
            return []

        ts_expr = build_or_tsquery_expression(terms)
        ts_query = func.to_tsquery("simple", ts_expr)
        rank_col = func.ts_rank_cd(CodeChunk.search_vector, ts_query, 32).label("keyword_score")

        stmt = (
            select(CodeChunk, rank_col)
            .where(
                CodeChunk.repository_id == repository_id,
                CodeChunk.search_vector.op("@@")(ts_query),
            )
            .order_by(desc(rank_col), CodeChunk.file_path, CodeChunk.start_line)
            .limit(top_k)
        )
        if language:
            stmt = stmt.where(CodeChunk.language == language.lower())
        if file_path_prefix:
            stmt = stmt.where(CodeChunk.file_path.startswith(file_path_prefix))

        rows = db.execute(stmt).all()
        results: list[RetrievedChunk] = []
        for idx, (db_chunk, score) in enumerate(rows, start=1):
            score_val = float(score or 0.0)
            results.append(
                RetrievedChunk.from_db_chunk(
                    db_chunk,
                    keyword_score=score_val,
                    keyword_rank=idx,
                    final_score=score_val,
                )
            )
        return results
