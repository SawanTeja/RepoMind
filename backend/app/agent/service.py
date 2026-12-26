"""Chat orchestration service wrapping the LangGraph RAG workflow and DB persistence."""

import logging
import time
import uuid
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from app.agent.graph import build_rag_graph, checkpointer_manager
from app.core.exceptions import ValidationError
from app.db.models import Conversation, Message, RepoFile, Repository, utcnow
from app.llm import BaseLLMProvider, create_llm_provider
from app.retrieval import HybridRetriever, get_hybrid_retriever

logger = logging.getLogger(__name__)


def build_repo_overview_hint(db: Session, repo: Repository, max_paths: int = 80) -> str:
    """Build a compact directory and file listing hint for query classification and rewriting."""
    paths = list(
        db.scalars(
            select(RepoFile.file_path)
            .where(RepoFile.repository_id == repo.id)
            .order_by(RepoFile.file_path)
            .limit(max_paths)
        )
    )
    langs = ", ".join(f"{lang} ({cnt})" for lang, cnt in list((repo.languages or {}).items())[:8])
    lines = [
        f"Languages: {langs or 'unknown'}",
        f"Indexed Files ({repo.file_count} total):",
    ]
    if paths:
        lines.extend(f"- {p}" for p in paths)
        if repo.file_count > len(paths):
            lines.append(f"... (+{repo.file_count - len(paths)} more files)")
    else:
        lines.append("- (none)")
    return "\n".join(lines)


def _derive_conversation_title(first_query: str) -> str:
    cleaned = " ".join(first_query.strip().split())
    if len(cleaned) <= 72:
        return cleaned or "New Conversation"
    return cleaned[:69].rstrip() + "..."


class ChatService:
    """Runs repository-scoped Q&A turns through LangGraph and persists messages."""

    def __init__(
        self,
        *,
        llm: BaseLLMProvider | None = None,
        retriever: HybridRetriever | None = None,
        checkpointer: BaseCheckpointSaver | None = None,
    ) -> None:
        self._llm = llm
        self._retriever = retriever
        self._checkpointer = checkpointer

    @property
    def llm(self) -> BaseLLMProvider:
        if self._llm is None:
            self._llm = create_llm_provider()
        return self._llm

    @property
    def retriever(self) -> HybridRetriever:
        if self._retriever is None:
            self._retriever = get_hybrid_retriever()
        return self._retriever

    @property
    def checkpointer(self) -> BaseCheckpointSaver | None:
        if self._checkpointer is not None:
            return self._checkpointer
        return checkpointer_manager.saver

    def ask(
        self,
        db: Session,
        *,
        conversation: Conversation,
        repo: Repository,
        content: str,
    ) -> tuple[Message, Message]:
        """Process a user question through the LangGraph workflow and persist both turns."""
        if repo.chunk_count <= 0 and repo.status != "ready":
            raise ValidationError(
                f"Repository '{repo.name}' is not ready for chat (status: {repo.status})."
            )

        cleaned_query = content.strip()
        if not cleaned_query:
            raise ValidationError("Message content cannot be empty.")

        # Load prior DB messages as fallback history when checkpointer has no state yet.
        prior_messages = list(
            db.scalars(
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(asc(Message.created_at))
            )
        )
        prior_history = [
            {"role": m.role, "content": m.content}
            for m in prior_messages[-10:]
        ]

        user_msg = Message(
            id=uuid.uuid4(),
            conversation_id=conversation.id,
            role="user",
            content=cleaned_query,
            citations=[],
            metadata_={},
        )
        db.add(user_msg)
        if not prior_messages and conversation.title == "New Conversation":
            conversation.title = _derive_conversation_title(cleaned_query)
        conversation.updated_at = utcnow()
        db.commit()
        db.refresh(user_msg)

        repo_hint = build_repo_overview_hint(db, repo)
        started = time.perf_counter()

        graph = build_rag_graph(
            llm=self.llm,
            retriever=self.retriever,
            db=db,
            checkpointer=self.checkpointer,
        )

        turn_input: dict[str, Any] = {
            "repository_id": str(repo.id),
            "repository_name": repo.name,
            "conversation_id": str(conversation.id),
            "mode": "study" if conversation.mode == "study" else "chat",
            "study_context": conversation.study_context,
            "repo_overview_hint": repo_hint,
            "original_query": cleaned_query,
            "current_query": cleaned_query,
        }
        # Only seed chat_history when no checkpointer is active or conversation is fresh.
        if self.checkpointer is None or not prior_messages:
            turn_input["chat_history"] = prior_history

        invoke_config = {"configurable": {"thread_id": str(conversation.id)}}
        final_state = graph.invoke(turn_input, config=invoke_config)
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)

        final_answer = str(final_state.get("final_answer") or final_state.get("draft_answer") or "")
        citations = list(final_state.get("citations") or [])
        trace_metadata = {
            "query_type": final_state.get("query_type", "code_lookup"),
            "retry_count": int(final_state.get("retry_count", 0)),
            "rewritten_queries": list(final_state.get("rewritten_queries") or []),
            "grounding_status": final_state.get("grounding_status", "verified"),
            "grounding_retries": int(final_state.get("grounding_retries", 0)),
            "retrieved_count": len(final_state.get("retrieved_chunks") or []),
            "latency_ms": latency_ms,
        }

        assistant_msg = Message(
            id=uuid.uuid4(),
            conversation_id=conversation.id,
            role="assistant",
            content=final_answer,
            citations=citations,
            metadata_=trace_metadata,
        )
        db.add(assistant_msg)
        conversation.updated_at = utcnow()
        db.commit()
        db.refresh(assistant_msg)

        logger.info(
            "Chat turn complete (repo=%s conv=%s type=%s grounding=%s retries=%d %.1fms)",
            repo.name,
            conversation.id,
            trace_metadata["query_type"],
            trace_metadata["grounding_status"],
            trace_metadata["retry_count"],
            latency_ms,
        )
        return user_msg, assistant_msg


def get_chat_service() -> ChatService:
    """FastAPI dependency returning a configured ChatService."""
    return ChatService()
