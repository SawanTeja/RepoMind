"""Study Mode REST API endpoints (architecture, explainers, quizzes, flashcards, interviews)."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.agent import ChatService, get_chat_service
from app.api.chat import _serialize_message
from app.core.exceptions import NotFoundError
from app.db.models import Conversation, Flashcard, Quiz, Repository, StudyArtifact
from app.db.session import get_db
from app.schemas.chat import ChatTurnResponse, CitationResponse
from app.schemas.study import (
    ExplainCodeRequest,
    FlashcardCreateRequest,
    FlashcardResponse,
    FlashcardStatusUpdateRequest,
    InterviewCreateRequest,
    QuizCreateRequest,
    QuizQuestionGrade,
    QuizQuestionResponse,
    QuizResponse,
    QuizSubmitRequest,
    QuizSubmitResponse,
    StudyArtifactResponse,
    StudyFollowUpRequest,
)
from app.study import StudyService, get_study_service

router = APIRouter(prefix="/api", tags=["study"])


def _get_repo_or_404(db: Session, repo_id: uuid.UUID) -> Repository:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise NotFoundError(f"Repository '{repo_id}' not found.")
    return repo


def _serialize_artifact(artifact: StudyArtifact, *, cached: bool = False) -> StudyArtifactResponse:
    return StudyArtifactResponse(
        id=artifact.id,
        repository_id=artifact.repository_id,
        artifact_type=artifact.artifact_type,
        target_key=artifact.target_key,
        commit_sha=artifact.commit_sha,
        title=artifact.title,
        content=artifact.content or {},
        cached=cached,
        created_at=artifact.created_at,
    )


def _serialize_quiz(quiz: Quiz) -> QuizResponse:
    return QuizResponse(
        id=quiz.id,
        repository_id=quiz.repository_id,
        title=quiz.title,
        topic=quiz.topic,
        difficulty=quiz.difficulty,
        commit_sha=quiz.commit_sha,
        questions=[QuizQuestionResponse.model_validate(q) for q in (quiz.questions or [])],
        last_attempt=quiz.last_attempt,
        created_at=quiz.created_at,
    )


def _serialize_flashcard(card: Flashcard) -> FlashcardResponse:
    card_status: Literal["new", "learning", "mastered"] = (
        card.status if card.status in {"new", "learning", "mastered"} else "new"  # type: ignore[assignment]
    )
    return FlashcardResponse(
        id=card.id,
        repository_id=card.repository_id,
        topic=card.topic,
        front=card.front,
        back=card.back,
        citations=[CitationResponse.model_validate(c) for c in (card.citations or [])],
        status=card_status,
        commit_sha=card.commit_sha,
        created_at=card.created_at,
        updated_at=card.updated_at,
    )


@router.post("/repos/{repo_id}/study/architecture", response_model=StudyArtifactResponse)
def get_or_generate_architecture(
    repo_id: uuid.UUID,
    refresh: bool = Query(default=False, description="Force regeneration ignoring cache"),
    db: Session = Depends(get_db),
    study_service: StudyService = Depends(get_study_service),
) -> StudyArtifactResponse:
    """Return a cached or freshly generated grounded architecture walkthrough."""
    repo = _get_repo_or_404(db, repo_id)
    artifact, from_cache = study_service.get_or_generate_architecture(db, repo, refresh=refresh)
    return _serialize_artifact(artifact, cached=from_cache)


@router.post("/repos/{repo_id}/study/explain", response_model=StudyArtifactResponse)
def explain_repository_code(
    repo_id: uuid.UUID,
    payload: ExplainCodeRequest,
    db: Session = Depends(get_db),
    study_service: StudyService = Depends(get_study_service),
) -> StudyArtifactResponse:
    """Explain an individual file, class, function, or key implementation details."""
    repo = _get_repo_or_404(db, repo_id)
    artifact, from_cache = study_service.explain_code(
        db,
        repo,
        file_path=payload.file_path,
        symbol_name=payload.symbol_name,
        focus=payload.focus,
        refresh=payload.refresh,
    )
    return _serialize_artifact(artifact, cached=from_cache)


@router.post(
    "/repos/{repo_id}/study/quizzes",
    response_model=QuizResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_study_quiz(
    repo_id: uuid.UUID,
    payload: QuizCreateRequest,
    db: Session = Depends(get_db),
    study_service: StudyService = Depends(get_study_service),
) -> QuizResponse:
    """Generate and save a repository-grounded multiple-choice quiz."""
    repo = _get_repo_or_404(db, repo_id)
    quiz = study_service.generate_quiz(
        db,
        repo,
        topic=payload.topic,
        file_path=payload.file_path,
        difficulty=payload.difficulty,
        num_questions=payload.num_questions,
    )
    return _serialize_quiz(quiz)


@router.get("/repos/{repo_id}/study/quizzes", response_model=list[QuizResponse])
def list_study_quizzes(
    repo_id: uuid.UUID,
    db: Session = Depends(get_db),
    study_service: StudyService = Depends(get_study_service),
) -> list[QuizResponse]:
    """List saved quizzes for a repository."""
    repo = _get_repo_or_404(db, repo_id)
    return [_serialize_quiz(q) for q in study_service.list_quizzes(db, repo.id)]


@router.post("/study/quizzes/{quiz_id}/submit", response_model=QuizSubmitResponse)
def submit_study_quiz(
    quiz_id: uuid.UUID,
    payload: QuizSubmitRequest,
    db: Session = Depends(get_db),
    study_service: StudyService = Depends(get_study_service),
) -> QuizSubmitResponse:
    """Grade answers to a quiz and return score, explanations, and citations."""
    quiz, attempt = study_service.submit_quiz(db, quiz_id, payload.answers)
    return QuizSubmitResponse(
        quiz_id=quiz.id,
        score=attempt["score"],
        total=attempt["total"],
        percentage=attempt["percentage"],
        submitted_at=attempt["submitted_at"],
        results=[QuizQuestionGrade.model_validate(item) for item in attempt["results"]],
    )


@router.post(
    "/repos/{repo_id}/study/flashcards",
    response_model=list[FlashcardResponse],
    status_code=status.HTTP_201_CREATED,
)
def create_study_flashcards(
    repo_id: uuid.UUID,
    payload: FlashcardCreateRequest,
    db: Session = Depends(get_db),
    study_service: StudyService = Depends(get_study_service),
) -> list[FlashcardResponse]:
    """Generate and save grounded revision flashcards."""
    repo = _get_repo_or_404(db, repo_id)
    cards = study_service.generate_flashcards(
        db,
        repo,
        topic=payload.topic,
        file_path=payload.file_path,
        count=payload.count,
    )
    return [_serialize_flashcard(c) for c in cards]


@router.get("/repos/{repo_id}/study/flashcards", response_model=list[FlashcardResponse])
def list_study_flashcards(
    repo_id: uuid.UUID,
    card_status: Literal["new", "learning", "mastered"] | None = Query(
        default=None, alias="status"
    ),
    db: Session = Depends(get_db),
    study_service: StudyService = Depends(get_study_service),
) -> list[FlashcardResponse]:
    """List saved flashcards for a repository, optionally filtered by mastery status."""
    repo = _get_repo_or_404(db, repo_id)
    cards = study_service.list_flashcards(db, repo.id, status=card_status)
    return [_serialize_flashcard(c) for c in cards]


@router.patch("/study/flashcards/{card_id}", response_model=FlashcardResponse)
def update_study_flashcard(
    card_id: uuid.UUID,
    payload: FlashcardStatusUpdateRequest,
    db: Session = Depends(get_db),
    study_service: StudyService = Depends(get_study_service),
) -> FlashcardResponse:
    """Update a flashcard's revision mastery status."""
    card = study_service.update_flashcard_status(db, card_id, payload.status)
    return _serialize_flashcard(card)


@router.delete("/study/flashcards/{card_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_study_flashcard(
    card_id: uuid.UUID,
    db: Session = Depends(get_db),
    study_service: StudyService = Depends(get_study_service),
) -> Response:
    """Delete an individual flashcard."""
    study_service.delete_flashcard(db, card_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/repos/{repo_id}/study/interviews",
    response_model=StudyArtifactResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_interview_questions(
    repo_id: uuid.UUID,
    payload: InterviewCreateRequest,
    db: Session = Depends(get_db),
    study_service: StudyService = Depends(get_study_service),
) -> StudyArtifactResponse:
    """Generate project-specific technical interview questions grounded in repository code."""
    repo = _get_repo_or_404(db, repo_id)
    artifact = study_service.generate_interview_questions(
        db,
        repo,
        topic=payload.topic,
        file_path=payload.file_path,
        count=payload.count,
    )
    return _serialize_artifact(artifact, cached=False)


@router.get("/repos/{repo_id}/study/interviews", response_model=list[StudyArtifactResponse])
def list_interview_questions(
    repo_id: uuid.UUID,
    db: Session = Depends(get_db),
    study_service: StudyService = Depends(get_study_service),
) -> list[StudyArtifactResponse]:
    """List saved technical interview question sets for a repository."""
    repo = _get_repo_or_404(db, repo_id)
    sets = study_service.list_interview_sets(db, repo.id)
    return [_serialize_artifact(item, cached=True) for item in sets]


@router.post("/repos/{repo_id}/study/follow-up", response_model=ChatTurnResponse)
def ask_study_follow_up(
    repo_id: uuid.UUID,
    payload: StudyFollowUpRequest,
    db: Session = Depends(get_db),
    chat_service: ChatService = Depends(get_chat_service),
) -> ChatTurnResponse:
    """Ask a grounded follow-up question during a Study Mode learning session."""
    repo = _get_repo_or_404(db, repo_id)

    conv: Conversation | None = None
    if payload.conversation_id is not None:
        conv = db.get(Conversation, payload.conversation_id)
        if conv is None or conv.repository_id != repo.id:
            raise NotFoundError(f"Study conversation '{payload.conversation_id}' not found.")
        if payload.study_context is not None:
            conv.study_context = payload.study_context
            db.commit()
    else:
        title_hint = (
            str(payload.study_context.get("title", "")).strip()
            if payload.study_context
            else ""
        )
        conv = Conversation(
            id=uuid.uuid4(),
            repository_id=repo.id,
            mode="study",
            title=f"Study: {title_hint[:60]}" if title_hint else "New Conversation",
            study_context=payload.study_context,
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

    user_msg, assistant_msg = chat_service.ask(
        db,
        conversation=conv,
        repo=repo,
        content=payload.question,
    )
    db.refresh(conv)
    return ChatTurnResponse(
        conversation_id=conv.id,
        conversation_title=conv.title,
        user_message=_serialize_message(user_msg),
        assistant_message=_serialize_message(assistant_msg),
    )
