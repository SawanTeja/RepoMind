"""Conversation management and LangGraph grounded RAG chat endpoints."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from app.agent import ChatService, get_chat_service
from app.core.exceptions import NotFoundError
from app.db.models import Conversation, Message, Repository
from app.db.session import get_db
from app.schemas.chat import (
    ChatMessageCreateRequest,
    ChatTurnResponse,
    CitationResponse,
    ConversationCreateRequest,
    ConversationDetailResponse,
    ConversationResponse,
    MessageResponse,
)

router = APIRouter(prefix="/api", tags=["chat"])


def _serialize_message(msg: Message) -> MessageResponse:
    return MessageResponse(
        id=msg.id,
        conversation_id=msg.conversation_id,
        role="assistant" if msg.role == "assistant" else "user",
        content=msg.content,
        citations=[CitationResponse.model_validate(c) for c in (msg.citations or [])],
        metadata=msg.metadata_ or {},
        created_at=msg.created_at,
    )


def _serialize_conversation(conv: Conversation, *, message_count: int) -> ConversationResponse:
    return ConversationResponse(
        id=conv.id,
        repository_id=conv.repository_id,
        mode="study" if conv.mode == "study" else "chat",
        title=conv.title,
        study_context=conv.study_context,
        message_count=message_count,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.post(
    "/repos/{repo_id}/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    repo_id: uuid.UUID,
    payload: ConversationCreateRequest,
    db: Session = Depends(get_db),
) -> ConversationResponse:
    """Create a new Chat or Study conversation thread scoped to a repository."""
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise NotFoundError(f"Repository '{repo_id}' not found.")

    title = (payload.title or "").strip() or "New Conversation"
    conv = Conversation(
        id=uuid.uuid4(),
        repository_id=repo.id,
        mode=payload.mode,
        title=title,
        study_context=payload.study_context,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return _serialize_conversation(conv, message_count=0)


@router.get("/repos/{repo_id}/conversations", response_model=list[ConversationResponse])
def list_conversations(
    repo_id: uuid.UUID,
    mode: Literal["chat", "study"] | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[ConversationResponse]:
    """List conversations for a repository ordered by most recently active."""
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise NotFoundError(f"Repository '{repo_id}' not found.")

    stmt = (
        select(Conversation)
        .where(Conversation.repository_id == repo.id)
        .order_by(desc(Conversation.updated_at))
    )
    if mode is not None:
        stmt = stmt.where(Conversation.mode == mode)

    convs = list(db.scalars(stmt))
    if not convs:
        return []

    conv_ids = [c.id for c in convs]
    counts = dict(
        db.execute(
            select(Message.conversation_id, func.count(Message.id))
            .where(Message.conversation_id.in_(conv_ids))
            .group_by(Message.conversation_id)
        ).all()
    )
    return [_serialize_conversation(c, message_count=int(counts.get(c.id, 0))) for c in convs]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> ConversationDetailResponse:
    """Fetch conversation metadata and full chronological message history."""
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.")

    messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conv.id)
            .order_by(asc(Message.created_at))
        )
    )
    base = _serialize_conversation(conv, message_count=len(messages))
    return ConversationDetailResponse(
        **base.model_dump(),
        messages=[_serialize_message(m) for m in messages],
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> Response:
    """Delete a conversation and all its messages."""
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.")

    db.delete(conv)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/conversations/{conversation_id}/messages", response_model=ChatTurnResponse)
def post_chat_message(
    conversation_id: uuid.UUID,
    payload: ChatMessageCreateRequest,
    db: Session = Depends(get_db),
    chat_service: ChatService = Depends(get_chat_service),
) -> ChatTurnResponse:
    """Ask a question about the repository through the LangGraph RAG workflow."""
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.")

    repo = db.get(Repository, conv.repository_id)
    if repo is None:
        raise NotFoundError(f"Repository '{conv.repository_id}' not found.")

    user_msg, assistant_msg = chat_service.ask(
        db,
        conversation=conv,
        repo=repo,
        content=payload.content,
    )
    db.refresh(conv)
    return ChatTurnResponse(
        conversation_id=conv.id,
        conversation_title=conv.title,
        user_message=_serialize_message(user_msg),
        assistant_message=_serialize_message(assistant_msg),
    )
