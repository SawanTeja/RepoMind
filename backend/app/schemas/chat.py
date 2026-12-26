"""Pydantic schemas for conversations, messages, citations, and workflow traces."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ConversationCreateRequest(BaseModel):
    mode: Literal["chat", "study"] = "chat"
    title: str | None = Field(default=None, max_length=255)
    study_context: dict[str, Any] | None = None


class CitationResponse(BaseModel):
    chunk_id: str
    file_path: str
    start_line: int
    end_line: int
    symbol_name: str | None = None
    snippet: str = ""


class MessageResponse(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    citations: list[CitationResponse] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ConversationResponse(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    mode: Literal["chat", "study"]
    title: str
    study_context: dict[str, Any] | None = None
    message_count: int = 0
    created_at: datetime
    updated_at: datetime


class ConversationDetailResponse(ConversationResponse):
    messages: list[MessageResponse] = Field(default_factory=list)


class ChatMessageCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)


class ChatTurnResponse(BaseModel):
    conversation_id: uuid.UUID
    conversation_title: str
    user_message: MessageResponse
    assistant_message: MessageResponse
