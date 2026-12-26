"""LangGraph workflow nodes for RepoMind's grounded codebase RAG pipeline."""

import logging
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.agent.citations import (
    strip_invalid_citations,
    validate_citations_against_chunks,
)
from app.agent.prompts import (
    build_classify_messages,
    build_generate_messages,
    build_grounding_check_messages,
    build_insufficient_context_messages,
    build_out_of_scope_answer,
    build_relevance_messages,
    build_rewrite_messages,
)
from app.agent.state import (
    AgentState,
    GroundingCheck,
    QueryClassification,
    QueryRewrite,
    RelevanceEvaluation,
)
from app.llm.base import BaseLLMProvider
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.models import RetrievedChunk

logger = logging.getLogger(__name__)

# Empirically calibrated floor for BGE cross-encoder logits (irrelevant queries score < -5.0).
DEFAULT_RERANK_LOGIT_FLOOR = -2.5
MAX_HISTORY_MESSAGES = 12


def _chunk_to_dict(chunk: RetrievedChunk) -> dict[str, Any]:
    return {
        "chunk_id": str(chunk.chunk_id),
        "repository_id": str(chunk.repository_id),
        "file_path": chunk.file_path,
        "language": chunk.language,
        "symbol_name": chunk.symbol_name,
        "symbol_type": chunk.symbol_type,
        "parent_symbol": chunk.parent_symbol,
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "content": chunk.content,
        "semantic_score": chunk.semantic_score,
        "keyword_score": chunk.keyword_score,
        "rrf_score": chunk.rrf_score,
        "rerank_score": chunk.rerank_score,
        "final_score": chunk.final_score,
    }


def _append_turn_history(
    history: list[dict[str, str]],
    user_query: str,
    assistant_answer: str,
) -> list[dict[str, str]]:
    updated = [
        *history,
        {"role": "user", "content": user_query},
        {"role": "assistant", "content": assistant_answer},
    ]
    return updated[-MAX_HISTORY_MESSAGES:]


class RAGGraphNodes:
    """Encapsulates the 6 workflow nodes bound to request-scoped dependencies."""

    def __init__(
        self,
        *,
        llm: BaseLLMProvider,
        retriever: HybridRetriever,
        db: Session,
        max_retries: int = 2,
        max_grounding_retries: int = 1,
        rerank_logit_floor: float = DEFAULT_RERANK_LOGIT_FLOOR,
    ) -> None:
        self.llm = llm
        self.retriever = retriever
        self.db = db
        self.max_retries = max_retries
        self.max_grounding_retries = max_grounding_retries
        self.rerank_logit_floor = rerank_logit_floor

    def classify_query(self, state: AgentState) -> dict[str, Any]:
        """Classify user intent and refine initial retrieval query with conversation context."""
        original_query = state["original_query"]
        study_context = state.get("study_context")
        messages = build_classify_messages(
            repo_name=state["repository_name"],
            repo_overview_hint=state.get("repo_overview_hint", ""),
            query=original_query,
            chat_history=state.get("chat_history", []),
            study_context=study_context,
        )
        classification = self.llm.generate_structured(
            messages,
            QueryClassification,
            temperature=0.0,
        )

        search_query = (classification.search_focus or "").strip() or original_query
        file_prefix = (classification.file_path_prefix or "").strip() or None
        if file_prefix is None and study_context and study_context.get("file_path"):
            file_prefix = str(study_context["file_path"])

        logger.info(
            "classify_query: type=%s prefix=%s query=%r",
            classification.query_type,
            file_prefix,
            search_query[:80],
        )
        return {
            "query_type": classification.query_type,
            "current_query": search_query,
            "file_path_prefix": file_prefix,
            "retry_count": 0,
            "rewritten_queries": [],
            "grounding_retries": 0,
            "grounding_feedback": "",
            "retrieved_chunks": [],
            "citations": [],
        }

    def handle_out_of_scope(self, state: AgentState) -> dict[str, Any]:
        """Return a polite scope-boundary response without running retrieval."""
        answer = build_out_of_scope_answer(state["repository_name"])
        return {
            "draft_answer": answer,
            "final_answer": answer,
            "citations": [],
            "grounding_status": "out_of_scope",
            "chat_history": _append_turn_history(
                state.get("chat_history", []),
                state["original_query"],
                answer,
            ),
        }

    def retrieve(self, state: AgentState) -> dict[str, Any]:
        """Execute hybrid retrieval (Qdrant + Postgres FTS + RRF) and BGE reranking."""
        repo_id = uuid.UUID(state["repository_id"])
        query = state.get("current_query") or state["original_query"]
        query_type = state.get("query_type", "code_lookup")
        retry_count = state.get("retry_count", 0)

        # Relax path filtering on retries so an overly narrow initial path doesn't hide matches.
        file_prefix = state.get("file_path_prefix") if retry_count == 0 else None
        top_k = 10 if query_type == "architecture" else 7

        result = self.retriever.retrieve(
            self.db,
            repo_id,
            query,
            mode="hybrid",
            top_k=top_k,
            candidate_k=20,
            use_reranker=True,
            file_path_prefix=file_prefix,
        )

        # Fallback without file_prefix immediately if narrow path filter returned nothing.
        if not result.chunks and file_prefix:
            result = self.retriever.retrieve(
                self.db,
                repo_id,
                query,
                mode="hybrid",
                top_k=top_k,
                candidate_k=20,
                use_reranker=True,
                file_path_prefix=None,
            )

        serialized = [_chunk_to_dict(c) for c in result.chunks]
        logger.info(
            "retrieve: query=%r hits=%d (sem=%d kw=%d retry=%d)",
            query[:80],
            len(serialized),
            result.semantic_candidates,
            result.keyword_candidates,
            retry_count,
        )
        return {"retrieved_chunks": serialized}

    def evaluate_relevance(self, state: AgentState) -> dict[str, Any]:
        """Judge whether retrieved chunks are sufficient to ground an accurate answer."""
        chunks = state.get("retrieved_chunks", [])
        if not chunks:
            return {
                "relevance_verdict": "insufficient",
                "relevance_reason": "No matching code chunks were retrieved for this query.",
            }

        top_rerank = chunks[0].get("rerank_score")
        if top_rerank is not None and float(top_rerank) < self.rerank_logit_floor:
            return {
                "relevance_verdict": "insufficient",
                "relevance_reason": (
                    f"Top reranker score ({float(top_rerank):.2f}) fell below relevance floor."
                ),
            }

        messages = build_relevance_messages(
            repo_name=state["repository_name"],
            query=state["original_query"],
            chunks=chunks[:5],
        )
        evaluation = self.llm.generate_structured(
            messages,
            RelevanceEvaluation,
            temperature=0.0,
        )
        logger.info(
            "evaluate_relevance: verdict=%s reason=%s",
            evaluation.verdict,
            evaluation.reason[:100],
        )
        return {
            "relevance_verdict": evaluation.verdict,
            "relevance_reason": evaluation.reason,
        }

    def rewrite_query(self, state: AgentState) -> dict[str, Any]:
        """Rewrite the search query using repository overview hints and prior failure reason."""
        next_retry = state.get("retry_count", 0) + 1
        previous_query = state.get("current_query") or state["original_query"]
        messages = build_rewrite_messages(
            repo_name=state["repository_name"],
            repo_overview_hint=state.get("repo_overview_hint", ""),
            original_query=state["original_query"],
            previous_query=previous_query,
            relevance_reason=state.get("relevance_reason", "Initial retrieval lacked relevance."),
            retry_count=next_retry,
        )
        rewritten = self.llm.generate_structured(
            messages,
            QueryRewrite,
            temperature=0.1,
        )
        new_query = rewritten.rewritten_query.strip()
        history_rewrites = [*state.get("rewritten_queries", []), new_query]
        logger.info("rewrite_query (retry %d): %r", next_retry, new_query[:80])
        return {
            "current_query": new_query,
            "retry_count": next_retry,
            "rewritten_queries": history_rewrites,
        }

    def generate_answer(self, state: AgentState) -> dict[str, Any]:
        """Synthesize a grounded answer citing retrieved [file_path:start-end] snippets."""
        messages = build_generate_messages(
            repo_name=state["repository_name"],
            query=state["original_query"],
            query_type=state.get("query_type", "code_lookup"),
            chunks=state.get("retrieved_chunks", []),
            chat_history=state.get("chat_history", []),
            study_context=state.get("study_context"),
            grounding_feedback=state.get("grounding_feedback", ""),
        )
        response = self.llm.generate(messages)
        return {"draft_answer": response.content.strip()}

    def generate_insufficient(self, state: AgentState) -> dict[str, Any]:
        """Generate an explicit non-hallucinating abstention when context is insufficient."""
        messages = build_insufficient_context_messages(
            repo_name=state["repository_name"],
            query=state["original_query"],
            rewritten_queries=state.get("rewritten_queries", []),
            chunks=state.get("retrieved_chunks", []),
        )
        response = self.llm.generate(messages)
        answer = response.content.strip()
        return {
            "draft_answer": answer,
            "final_answer": answer,
            "citations": [],
            "grounding_status": "insufficient_context",
            "chat_history": _append_turn_history(
                state.get("chat_history", []),
                state["original_query"],
                answer,
            ),
        }

    def validate_grounding(self, state: AgentState) -> dict[str, Any]:
        """Deterministically verify citations and run LLM grounding support check."""
        draft = state.get("draft_answer", "")
        chunks = state.get("retrieved_chunks", [])
        retries_so_far = state.get("grounding_retries", 0)

        citation_result = validate_citations_against_chunks(draft, chunks)

        messages = build_grounding_check_messages(
            query=state["original_query"],
            draft_answer=draft,
            chunks=chunks,
        )
        check = self.llm.generate_structured(
            messages,
            GroundingCheck,
            temperature=0.0,
        )

        needs_correction = citation_result.has_invalid or (not check.is_grounded)
        if needs_correction and retries_so_far < self.max_grounding_retries:
            feedback_parts: list[str] = []
            if citation_result.has_invalid:
                bad_list = ", ".join(ref.raw_text for ref in citation_result.invalid_refs)
                feedback_parts.append(
                    f"These citations do not match the retrieved Evidence snippets: {bad_list}."
                )
            if not check.is_grounded:
                if check.unsupported_claims:
                    feedback_parts.append(
                        "Unsupported claims: " + "; ".join(check.unsupported_claims)
                    )
                if check.feedback:
                    feedback_parts.append(check.feedback)

            logger.info(
                "validate_grounding requesting regeneration (attempt %d): %s",
                retries_so_far + 1,
                " ".join(feedback_parts)[:160],
            )
            return {
                "grounding_retries": retries_so_far + 1,
                "grounding_feedback": " ".join(feedback_parts),
                "grounding_status": "revised",
            }

        final_text = draft
        if citation_result.has_invalid:
            final_text = strip_invalid_citations(final_text, citation_result.invalid_refs)

        status_value = (
            "verified"
            if (check.is_grounded and not citation_result.has_invalid and retries_so_far == 0)
            else "revised"
        )
        return {
            "final_answer": final_text,
            "citations": citation_result.valid_citations,
            "grounding_status": status_value,
            "grounding_feedback": "",
            "chat_history": _append_turn_history(
                state.get("chat_history", []),
                state["original_query"],
                final_text,
            ),
        }
