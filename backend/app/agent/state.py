"""LangGraph agent state definition and structured LLM output schemas."""

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field

QueryType = Literal[
    "code_lookup",
    "architecture",
    "explanation",
    "debugging",
    "out_of_scope",
]
RelevanceVerdict = Literal["relevant", "insufficient"]
GroundingStatus = Literal["verified", "revised", "insufficient_context", "out_of_scope"]


class QueryClassification(BaseModel):
    """Structured output from the classify_query node."""

    query_type: QueryType
    search_focus: str | None = Field(
        default=None,
        description="Optional sharpened search phrase incorporating conversation/study context.",
    )
    file_path_prefix: str | None = Field(
        default=None,
        description="Optional directory or file path prefix when the question targets a path.",
    )
    reasoning: str = ""


class RelevanceEvaluation(BaseModel):
    """Structured output from the evaluate_relevance node."""

    verdict: RelevanceVerdict
    reason: str


class QueryRewrite(BaseModel):
    """Structured output from the rewrite_query node."""

    rewritten_query: str = Field(..., min_length=2)
    rationale: str = ""


class GroundingCheck(BaseModel):
    """Structured output from the validate_grounding node."""

    is_grounded: bool
    unsupported_claims: list[str] = Field(default_factory=list)
    feedback: str = ""


class Citation(BaseModel):
    """Verified source code citation returned alongside an assistant response."""

    chunk_id: str
    file_path: str
    start_line: int
    end_line: int
    symbol_name: str | None = None
    snippet: str


class AgentState(TypedDict, total=False):
    """Serializable state managed by LangGraph across workflow nodes and checkpoints."""

    # Scope & persistent conversation state
    repository_id: str
    repository_name: str
    conversation_id: str
    mode: Literal["chat", "study"]
    study_context: dict[str, Any] | None
    repo_overview_hint: str
    chat_history: list[dict[str, str]]

    # Per-turn workflow state
    original_query: str
    current_query: str
    query_type: QueryType
    file_path_prefix: str | None
    retrieved_chunks: list[dict[str, Any]]
    relevance_verdict: RelevanceVerdict
    relevance_reason: str
    retry_count: int
    rewritten_queries: list[str]

    # Answer generation & grounding state
    draft_answer: str
    final_answer: str
    citations: list[dict[str, Any]]
    grounding_status: GroundingStatus
    grounding_feedback: str
    grounding_retries: int
