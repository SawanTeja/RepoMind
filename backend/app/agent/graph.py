"""LangGraph StateGraph assembly and PostgreSQL checkpointer lifecycle."""

import logging
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from psycopg_pool import ConnectionPool
from sqlalchemy.orm import Session

from app.agent.nodes import DEFAULT_RERANK_LOGIT_FLOOR, RAGGraphNodes
from app.agent.state import AgentState
from app.core.config import Settings, get_settings
from app.llm.base import BaseLLMProvider
from app.retrieval.hybrid import HybridRetriever

logger = logging.getLogger(__name__)


def build_rag_graph(
    *,
    llm: BaseLLMProvider,
    retriever: HybridRetriever,
    db: Session,
    checkpointer: BaseCheckpointSaver | None = None,
    max_retries: int = 2,
    max_grounding_retries: int = 1,
    rerank_logit_floor: float = DEFAULT_RERANK_LOGIT_FLOOR,
) -> Any:
    """Compile the single-agent LangGraph RAG workflow with optional checkpoint persistence."""
    nodes = RAGGraphNodes(
        llm=llm,
        retriever=retriever,
        db=db,
        max_retries=max_retries,
        max_grounding_retries=max_grounding_retries,
        rerank_logit_floor=rerank_logit_floor,
    )

    def route_after_classify(state: AgentState) -> str:
        if state.get("query_type") == "out_of_scope":
            return "handle_out_of_scope"
        return "retrieve"

    def route_after_relevance(state: AgentState) -> str:
        if state.get("relevance_verdict") == "relevant":
            return "generate_answer"
        if state.get("retry_count", 0) < max_retries:
            return "rewrite_query"
        return "generate_insufficient"

    def route_after_grounding(state: AgentState) -> str:
        if state.get("grounding_feedback"):
            return "generate_answer"
        return END

    builder: StateGraph = StateGraph(AgentState)
    builder.add_node("classify_query", nodes.classify_query)
    builder.add_node("handle_out_of_scope", nodes.handle_out_of_scope)
    builder.add_node("retrieve", nodes.retrieve)
    builder.add_node("evaluate_relevance", nodes.evaluate_relevance)
    builder.add_node("rewrite_query", nodes.rewrite_query)
    builder.add_node("generate_answer", nodes.generate_answer)
    builder.add_node("generate_insufficient", nodes.generate_insufficient)
    builder.add_node("validate_grounding", nodes.validate_grounding)

    builder.add_edge(START, "classify_query")
    builder.add_conditional_edges(
        "classify_query",
        route_after_classify,
        {
            "handle_out_of_scope": "handle_out_of_scope",
            "retrieve": "retrieve",
        },
    )
    builder.add_edge("handle_out_of_scope", END)
    builder.add_edge("retrieve", "evaluate_relevance")
    builder.add_conditional_edges(
        "evaluate_relevance",
        route_after_relevance,
        {
            "generate_answer": "generate_answer",
            "rewrite_query": "rewrite_query",
            "generate_insufficient": "generate_insufficient",
        },
    )
    builder.add_edge("rewrite_query", "retrieve")
    builder.add_edge("generate_insufficient", END)
    builder.add_edge("generate_answer", "validate_grounding")
    builder.add_conditional_edges(
        "validate_grounding",
        route_after_grounding,
        {
            "generate_answer": "generate_answer",
            END: END,
        },
    )

    return builder.compile(checkpointer=checkpointer)


class CheckpointerManager:
    """Manages a shared psycopg ConnectionPool + LangGraph PostgresSaver."""

    def __init__(self) -> None:
        self._pool: ConnectionPool | None = None
        self._saver: PostgresSaver | None = None

    def initialize(self, settings: Settings | None = None) -> PostgresSaver:
        if self._saver is not None:
            return self._saver
        cfg = settings or get_settings()
        self._pool = ConnectionPool(
            conninfo=cfg.psycopg_database_url,
            max_size=10,
            open=True,
            kwargs={"autocommit": True, "prepare_threshold": 0},
        )
        self._saver = PostgresSaver(self._pool)
        self._saver.setup()
        logger.info("Initialized LangGraph PostgresSaver checkpointer.")
        return self._saver

    @property
    def saver(self) -> PostgresSaver | None:
        return self._saver

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None
            self._saver = None
            logger.info("Closed LangGraph PostgresSaver connection pool.")


checkpointer_manager = CheckpointerManager()
