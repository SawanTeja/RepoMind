"""Pydantic schemas for Study Mode endpoints."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.chat import CitationResponse


class StudyArtifactResponse(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    artifact_type: str
    target_key: str
    commit_sha: str
    title: str
    content: dict[str, Any]
    cached: bool = False
    created_at: datetime


class ExplainCodeRequest(BaseModel):
    file_path: str = Field(..., min_length=1, max_length=500)
    symbol_name: str | None = Field(default=None, max_length=255)
    focus: Literal["overview", "implementation_details"] = "overview"
    refresh: bool = False


class QuizCreateRequest(BaseModel):
    topic: str | None = Field(default=None, max_length=300)
    file_path: str | None = Field(default=None, max_length=500)
    difficulty: Literal["beginner", "intermediate", "advanced"] = "intermediate"
    num_questions: int = Field(default=5, ge=2, le=15)


class QuizQuestionResponse(BaseModel):
    id: str
    question: str
    options: list[str]
    correct_index: int
    explanation: str
    citations: list[CitationResponse] = Field(default_factory=list)


class QuizResponse(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    title: str
    topic: str | None = None
    difficulty: str
    commit_sha: str
    questions: list[QuizQuestionResponse]
    last_attempt: dict[str, Any] | None = None
    created_at: datetime


class QuizSubmitRequest(BaseModel):
    answers: dict[str, int] = Field(..., description="Map of question_id -> selected option index")


class QuizQuestionGrade(BaseModel):
    question_id: str
    selected_index: int | None = None
    correct_index: int
    is_correct: bool
    explanation: str
    citations: list[CitationResponse] = Field(default_factory=list)


class QuizSubmitResponse(BaseModel):
    quiz_id: uuid.UUID
    score: int
    total: int
    percentage: float
    submitted_at: str
    results: list[QuizQuestionGrade]


class FlashcardCreateRequest(BaseModel):
    topic: str | None = Field(default=None, max_length=300)
    file_path: str | None = Field(default=None, max_length=500)
    count: int = Field(default=6, ge=2, le=20)


class FlashcardStatusUpdateRequest(BaseModel):
    status: Literal["new", "learning", "mastered"]


class FlashcardResponse(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    topic: str | None = None
    front: str
    back: str
    citations: list[CitationResponse] = Field(default_factory=list)
    status: Literal["new", "learning", "mastered"]
    commit_sha: str
    created_at: datetime
    updated_at: datetime


class InterviewCreateRequest(BaseModel):
    topic: str | None = Field(default=None, max_length=300)
    file_path: str | None = Field(default=None, max_length=500)
    count: int = Field(default=6, ge=2, le=15)


class StudyFollowUpRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    conversation_id: uuid.UUID | None = None
    study_context: dict[str, Any] | None = None
