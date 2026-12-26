"""Prompt builders for each LangGraph RAG workflow node."""

from typing import Any

from app.llm.base import ChatMessage


def format_chat_history(chat_history: list[dict[str, str]], max_turns: int = 6) -> str:
    """Format recent conversation history concisely for prompt injection."""
    if not chat_history:
        return "None"
    recent = chat_history[-max_turns:]
    lines = []
    for turn in recent:
        role = turn.get("role", "user").upper()
        content = turn.get("content", "").strip()
        if len(content) > 500:
            content = content[:497] + "..."
        lines.append(f"{role}: {content}")
    return "\n".join(lines)


def format_chunks_for_prompt(chunks: list[dict[str, Any]], max_chars_per_chunk: int = 2400) -> str:
    """Render retrieved chunks with explicit [file_path:start_line-end_line] headers."""
    if not chunks:
        return "No retrieved code snippets."

    blocks: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        path = chunk["file_path"]
        start_line = chunk["start_line"]
        end_line = chunk["end_line"]
        symbol = chunk.get("symbol_name")
        parent = chunk.get("parent_symbol")
        lang = chunk.get("language", "")
        header = f"### Evidence {idx}: [{path}:{start_line}-{end_line}]"
        if symbol:
            qualified = f"{parent}.{symbol}" if parent else symbol
            header += f" (symbol: {qualified})"
        body = str(chunk.get("content", ""))[:max_chars_per_chunk]
        blocks.append(f"{header}\n```{lang}\n{body}\n```")
    return "\n\n".join(blocks)


def format_study_context(study_context: dict[str, Any] | None) -> str:
    if not study_context:
        return ""
    lines = ["Active Study Context:"]
    for key in ("artifact_type", "title", "file_path", "symbol_name", "topic", "excerpt"):
        val = study_context.get(key)
        if val:
            lines.append(f"- {key}: {str(val)[:400]}")
    return "\n".join(lines) if len(lines) > 1 else ""


def build_classify_messages(
    *,
    repo_name: str,
    repo_overview_hint: str,
    query: str,
    chat_history: list[dict[str, str]],
    study_context: dict[str, Any] | None = None,
) -> list[ChatMessage]:
    system = (
        "You are a query classifier for RepoMind, an AI codebase assistant.\n"
        "Classify the user's question about the connected repository into exactly one query_type:\n"
        "- code_lookup: finding a specific function, class, endpoint, config, or implementation.\n"
        "- architecture: high-level structure, data flow, modules, or tech stack.\n"
        "- explanation: explaining how a file, symbol, algorithm, or study item works.\n"
        "- debugging: diagnosing errors, edge cases, or unexpected behavior in the repo.\n"
        "- out_of_scope: completely unrelated to the repository or software engineering "
        "(e.g., cooking recipes, weather, celebrity trivia, general life advice).\n\n"
        "If the question is a follow-up referencing prior turns or study context (e.g., 'what does "
        "it return?'), produce a standalone `search_focus` query suitable for code retrieval. "
        "Only set `file_path_prefix` if the user explicitly targets a specific file or directory."
    )
    study_block = format_study_context(study_context)
    user = (
        f"Repository: {repo_name}\n"
        f"Repository Overview:\n{repo_overview_hint}\n\n"
        f"{study_block}\n\n"
        f"Recent Conversation:\n{format_chat_history(chat_history)}\n\n"
        f"User Question: {query}"
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]


def build_relevance_messages(
    *,
    repo_name: str,
    query: str,
    chunks: list[dict[str, Any]],
) -> list[ChatMessage]:
    system = (
        "You evaluate whether retrieved repository code snippets contain enough relevant evidence "
        "to answer the user's question accurately.\n"
        "Return verdict='relevant' if at least one snippet directly helps answer the question, "
        "or verdict='insufficient' if the snippets are off-topic or missing the key code needed."
    )
    user = (
        f"Repository: {repo_name}\n"
        f"Question: {query}\n\n"
        f"Retrieved Snippets:\n{format_chunks_for_prompt(chunks, max_chars_per_chunk=1200)}"
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]


def build_rewrite_messages(
    *,
    repo_name: str,
    repo_overview_hint: str,
    original_query: str,
    previous_query: str,
    relevance_reason: str,
    retry_count: int,
) -> list[ChatMessage]:
    system = (
        "You rewrite codebase search queries when initial retrieval was insufficient.\n"
        "Use the repository directory/file overview to translate conceptual phrasing into "
        "concrete file names, symbol names, or domain keywords likely present in the codebase. "
        "Return a concise, focused search query."
    )
    user = (
        f"Repository: {repo_name}\n"
        f"Repository Overview:\n{repo_overview_hint}\n\n"
        f"Original User Question: {original_query}\n"
        f"Previous Search Query (attempt {retry_count}): {previous_query}\n"
        f"Why retrieval was insufficient: {relevance_reason}\n\n"
        "Produce a better `rewritten_query`."
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]


def build_generate_messages(
    *,
    repo_name: str,
    query: str,
    query_type: str,
    chunks: list[dict[str, Any]],
    chat_history: list[dict[str, str]],
    study_context: dict[str, Any] | None = None,
    grounding_feedback: str = "",
) -> list[ChatMessage]:
    system = (
        f"You are RepoMind, a precise codebase assistant answering questions about '{repo_name}'.\n"
        "STRICT GROUNDING RULES:\n"
        "1. Base every technical claim strictly on the provided Evidence snippets.\n"
        "2. Cite exact sources inline using the format [file_path:start_line-end_line] matching "
        "the Evidence headers (for example: [src/app.py:10-24]).\n"
        "3. NEVER invent file paths, line numbers, functions, or behavior not shown in Evidence.\n"
        "4. If part of the question is not covered by the snippets, explicitly state what is not "
        "found in the retrieved repository code.\n"
        "5. Keep explanations clear, concise, and helpful for a developer studying this codebase."
    )
    study_block = format_study_context(study_context)
    feedback_block = (
        f"\nIMPORTANT CORRECTION FROM GROUNDING VALIDATOR:\n{grounding_feedback}\n"
        "Revise your answer so every claim and [file_path:start_line-end_line] citation strictly "
        "matches the Evidence snippets below.\n"
        if grounding_feedback
        else ""
    )
    user = (
        f"Query Type: {query_type}\n"
        f"{study_block}\n"
        f"{feedback_block}\n"
        f"Recent Conversation:\n{format_chat_history(chat_history)}\n\n"
        f"Evidence Snippets:\n{format_chunks_for_prompt(chunks)}\n\n"
        f"User Question: {query}"
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]


def build_insufficient_context_messages(
    *,
    repo_name: str,
    query: str,
    rewritten_queries: list[str],
    chunks: list[dict[str, Any]],
) -> list[ChatMessage]:
    system = (
        f"You are RepoMind answering a question about repository '{repo_name}'.\n"
        "Retrieval did NOT find sufficient evidence in the indexed repository to answer this "
        "question reliably.\n"
        "DO NOT guess or hallucinate implementation details. Clearly tell the user that the "
        "indexed repository does not appear to contain sufficient information to answer this "
        "question, briefly note what files/queries were checked if helpful, and suggest how they "
        "can narrow the question (e.g., naming a specific file or symbol)."
    )
    searched_files = sorted({str(c.get("file_path", "")) for c in chunks if c.get("file_path")})
    user = (
        f"User Question: {query}\n"
        f"Queries Tried: {', '.join(rewritten_queries) if rewritten_queries else query}\n"
        f"Closest Files Checked: {', '.join(searched_files[:8]) if searched_files else 'None'}"
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]


def build_grounding_check_messages(
    *,
    query: str,
    draft_answer: str,
    chunks: list[dict[str, Any]],
) -> list[ChatMessage]:
    system = (
        "You are a strict grounding validator for a RAG codebase assistant.\n"
        "Check whether the draft answer's technical claims are supported by the Evidence.\n"
        "Set `is_grounded=true` if the answer accurately reflects the code (or honestly states "
        "what is missing). Set `is_grounded=false` if it fabricates functions, files, APIs, or "
        "behavior contradicted by or absent from the Evidence, and list concrete "
        "`unsupported_claims` plus actionable `feedback`."
    )
    user = (
        f"Question: {query}\n\n"
        f"Evidence Snippets:\n{format_chunks_for_prompt(chunks, max_chars_per_chunk=1400)}\n\n"
        f"Draft Answer:\n{draft_answer}"
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]


def build_out_of_scope_answer(repo_name: str) -> str:
    """Return a clean, deterministic response for clearly out-of-scope questions."""
    return (
        f"I can only answer technical questions grounded in the connected repository "
        f"**{repo_name}**. Please ask about its architecture, files, functions, implementation "
        "details, or debugging issues."
    )
