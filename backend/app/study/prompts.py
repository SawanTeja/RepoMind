"""Structured output models and grounded prompt templates for Study Mode."""

from typing import Literal

from pydantic import BaseModel, Field

from app.llm.base import ChatMessage
from app.study.context_builder import StudyContextBundle, format_evidence_blocks

# ---------------------------------------------------------------------------
# Structured LLM generation schemas (validated via Pydantic)
# ---------------------------------------------------------------------------


class StudyCitationRef(BaseModel):
    file_path: str
    start_line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)


class ArchitectureComponent(BaseModel):
    name: str
    purpose: str
    key_files: list[str] = Field(default_factory=list)


class ArchitectureOutput(BaseModel):
    summary: str
    tech_stack: list[str] = Field(default_factory=list)
    directory_guide: list[str] = Field(default_factory=list)
    components: list[ArchitectureComponent] = Field(default_factory=list)
    data_flow: str
    key_entrypoints: list[str] = Field(default_factory=list)
    implementation_highlights: list[str] = Field(default_factory=list)
    citations: list[StudyCitationRef] = Field(default_factory=list)


class ExplanationDetailItem(BaseModel):
    title: str
    explanation: str
    citation: StudyCitationRef | None = None


class CodeExplanationOutput(BaseModel):
    title: str
    overview: str
    how_it_works: str
    key_implementation_details: list[ExplanationDetailItem] = Field(default_factory=list)
    dependencies_and_interactions: list[str] = Field(default_factory=list)
    edge_cases_and_notes: list[str] = Field(default_factory=list)
    citations: list[StudyCitationRef] = Field(default_factory=list)


class GeneratedQuizQuestion(BaseModel):
    question: str
    options: list[str] = Field(..., min_length=4, max_length=4)
    correct_index: int = Field(..., ge=0, le=3)
    explanation: str
    citations: list[StudyCitationRef] = Field(default_factory=list)


class QuizGenerationOutput(BaseModel):
    title: str
    questions: list[GeneratedQuizQuestion] = Field(..., min_length=1)


class GeneratedFlashcard(BaseModel):
    front: str
    back: str
    citations: list[StudyCitationRef] = Field(default_factory=list)


class FlashcardGenerationOutput(BaseModel):
    cards: list[GeneratedFlashcard] = Field(..., min_length=1)


class GeneratedInterviewQuestion(BaseModel):
    category: Literal["architecture", "implementation", "debugging", "tradeoffs"]
    difficulty: Literal["junior", "mid", "senior"]
    question: str
    why_it_matters: str
    talking_points: list[str] = Field(..., min_length=2)
    follow_up_questions: list[str] = Field(default_factory=list)
    citations: list[StudyCitationRef] = Field(default_factory=list)


class InterviewGenerationOutput(BaseModel):
    title: str
    questions: list[GeneratedInterviewQuestion] = Field(..., min_length=1)


# ---------------------------------------------------------------------------
# Prompt builders
# ---------------------------------------------------------------------------


def build_architecture_messages(bundle: StudyContextBundle) -> list[ChatMessage]:
    system = (
        f"You are RepoMind Study Mode teaching a developer the architecture of "
        f"'{bundle.repository_name}'.\n"
        "STRICT GROUNDING RULES:\n"
        "1. Base every component, file path, tech stack item, and data-flow claim strictly on the "
        "provided File Tree, Symbol Map, and Code Snippets.\n"
        "2. Do NOT guess frameworks, databases, or files not shown in the repository evidence.\n"
        "3. Provide accurate citations (`file_path`, `start_line`, `end_line`) matching the "
        "Snippet headers.\n"
        "4. Include clear `implementation_highlights` calling out notable patterns or design "
        "choices visible in the code."
    )
    user = (
        f"{bundle.directory_summary}\n\n"
        f"Key Symbols:\n{bundle.symbol_map}\n\n"
        f"Representative Code Snippets:\n{format_evidence_blocks(bundle.evidence_chunks)}"
    )
    return [ChatMessage(role="system", content=system), ChatMessage(role="user", content=user)]


def build_code_explanation_messages(
    bundle: StudyContextBundle,
    *,
    file_path: str,
    symbol_name: str | None = None,
    focus: str = "overview",
) -> list[ChatMessage]:
    target = f"symbol `{symbol_name}` in `{file_path}`" if symbol_name else f"file `{file_path}`"
    focus_note = (
        "Emphasize non-obvious implementation details, invariants, error handling, and design "
        "tradeoffs in `key_implementation_details`."
        if focus == "implementation_details"
        else "Give a clear, developer-friendly walkthrough covering purpose, step-by-step control "
        "flow, key implementation details, interactions, and edge cases."
    )
    system = (
        f"You are RepoMind Study Mode explaining {target} from '{bundle.repository_name}'.\n"
        f"{focus_note}\n"
        "STRICT GROUNDING RULES:\n"
        "1. Only describe behavior directly visible in the provided Code Snippets.\n"
        "2. Attach exact citations (`file_path`, `start_line`, `end_line`) from the Snippets.\n"
        "3. Never invent callers, parameters, or side effects absent from the snippets."
    )
    user = (
        f"Target: {target}\n\n"
        f"Code Snippets (target + cross-references):\n"
        f"{format_evidence_blocks(bundle.evidence_chunks)}"
    )
    return [ChatMessage(role="system", content=system), ChatMessage(role="user", content=user)]


def build_quiz_messages(
    bundle: StudyContextBundle,
    *,
    difficulty: str,
    num_questions: int,
    topic: str | None = None,
) -> list[ChatMessage]:
    topic_label = topic or bundle.target_label
    system = (
        f"You are RepoMind Study Mode generating a {difficulty}-level multiple-choice quiz "
        f"({num_questions} questions) grounded strictly in repository '{bundle.repository_name}'.\n"
        "REQUIREMENTS:\n"
        "1. Every question MUST test real code, architecture, control flow, or implementation "
        "details shown in the Snippets below—never generic trivia.\n"
        "2. Each question must have exactly 4 plausible options, a 0-based `correct_index`, "
        "a clear explanation, and exact citations (`file_path`, `start_line`, `end_line`).\n"
        "3. Distractor options should be realistic but clearly wrong given the actual code."
    )
    user = (
        f"Quiz Focus: {topic_label}\n"
        f"Difficulty: {difficulty}\n"
        f"Number of Questions: {num_questions}\n\n"
        f"Repository Overview:\n{bundle.directory_summary}\n\n"
        f"Code Snippets:\n{format_evidence_blocks(bundle.evidence_chunks)}"
    )
    return [ChatMessage(role="system", content=system), ChatMessage(role="user", content=user)]


def build_flashcard_messages(
    bundle: StudyContextBundle,
    *,
    count: int,
    topic: str | None = None,
) -> list[ChatMessage]:
    topic_label = topic or bundle.target_label
    system = (
        f"You are RepoMind Study Mode generating {count} concise revision flashcards grounded "
        f"strictly in repository '{bundle.repository_name}'.\n"
        "REQUIREMENTS:\n"
        "1. `front`: a focused recall prompt referencing an actual component, file, function, "
        "or pattern from the repository.\n"
        "2. `back`: a crisp, accurate answer (2-4 sentences max) grounded strictly in the code.\n"
        "3. Include exact `citations` (`file_path`, `start_line`, `end_line`) matching Snippets."
    )
    user = (
        f"Flashcard Topic: {topic_label}\n"
        f"Count: {count}\n\n"
        f"Code Snippets:\n{format_evidence_blocks(bundle.evidence_chunks)}"
    )
    return [ChatMessage(role="system", content=system), ChatMessage(role="user", content=user)]


def build_interview_messages(
    bundle: StudyContextBundle,
    *,
    count: int,
    topic: str | None = None,
) -> list[ChatMessage]:
    topic_label = topic or bundle.target_label
    system = (
        f"You are a senior staff engineer preparing {count} realistic technical interview "
        f"questions specifically about the candidate's project '{bundle.repository_name}'.\n"
        "REQUIREMENTS:\n"
        "1. Ask concrete, project-specific questions referencing real files, functions, data flow, "
        "error handling, or architectural tradeoffs visible in the Snippets.\n"
        "2. Cover a mix of categories (`architecture`, `implementation`, `debugging`, "
        "`tradeoffs`).\n"
        "3. Provide actionable `talking_points` grounded in the actual code, 1-2 realistic "
        "`follow_up_questions`, and exact `citations` (`file_path`, `start_line`, `end_line`)."
    )
    user = (
        f"Interview Focus: {topic_label}\n"
        f"Number of Questions: {count}\n\n"
        f"Repository Overview:\n{bundle.directory_summary}\n\n"
        f"Key Symbols:\n{bundle.symbol_map}\n\n"
        f"Code Snippets:\n{format_evidence_blocks(bundle.evidence_chunks)}"
    )
    return [ChatMessage(role="system", content=system), ChatMessage(role="user", content=user)]
