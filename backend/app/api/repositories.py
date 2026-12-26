"""Repository CRUD, indexing status, file/symbol tree, and code snippet endpoints."""

import logging
import uuid
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.db.models import CodeChunk, IndexingJob, RepoFile, Repository
from app.db.qdrant import get_qdrant_client
from app.db.session import get_db
from app.ingestion.git_client import remove_repo_directory
from app.ingestion.pipeline import (
    delete_repository_vectors,
    is_repo_indexing_locked,
    run_indexing_in_background,
)
from app.ingestion.validator import ensure_safe_subpath, validate_github_url
from app.schemas.repository import (
    FileContentResponse,
    IndexingJobResponse,
    RepoFileListResponse,
    RepoFileResponse,
    RepositoryCreateRequest,
    RepositoryDetailResponse,
    RepositoryResponse,
    RepositoryStatusResponse,
    SymbolSummary,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/repos", tags=["repositories"])


def get_indexing_dispatcher() -> Callable[..., None]:
    """Dependency returning the background indexing runner (overridable in tests)."""
    return run_indexing_in_background


def _get_repo_or_404(db: Session, repo_id: uuid.UUID) -> Repository:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise NotFoundError(f"Repository '{repo_id}' not found.")
    return repo


def _get_latest_job(db: Session, repo_id: uuid.UUID) -> IndexingJob | None:
    return db.scalar(
        select(IndexingJob)
        .where(IndexingJob.repository_id == repo_id)
        .order_by(desc(IndexingJob.created_at))
        .limit(1)
    )


@router.post("", response_model=RepositoryDetailResponse, status_code=status.HTTP_201_CREATED)
def connect_repository(
    payload: RepositoryCreateRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    dispatcher: Callable[..., None] = Depends(get_indexing_dispatcher),
) -> RepositoryDetailResponse:
    """Validate a public GitHub URL, register the repository, and trigger initial indexing."""
    parsed = validate_github_url(payload.url)

    existing = db.scalar(select(Repository).where(Repository.url == parsed.canonical_url))
    if existing is not None:
        raise ConflictError(f"Repository '{parsed.full_name}' is already connected.")

    repo = Repository(
        id=uuid.uuid4(),
        url=parsed.canonical_url,
        name=parsed.full_name,
        status="pending",
        status_message="Queued for initial indexing...",
    )
    job = IndexingJob(
        id=uuid.uuid4(),
        repository_id=repo.id,
        job_type="full",
        status="queued",
    )
    db.add(repo)
    db.add(job)
    db.commit()
    db.refresh(repo)
    db.refresh(job)

    background_tasks.add_task(dispatcher, repo.id, job.id, force_full=True)

    return RepositoryDetailResponse(
        **RepositoryResponse.model_validate(repo).model_dump(),
        latest_job=IndexingJobResponse.model_validate(job),
    )


@router.get("", response_model=list[RepositoryResponse])
def list_repositories(db: Session = Depends(get_db)) -> list[RepositoryResponse]:
    """List all connected repositories sorted by most recently updated."""
    repos = list(db.scalars(select(Repository).order_by(desc(Repository.updated_at))))
    return [RepositoryResponse.model_validate(repo) for repo in repos]


@router.get("/{repo_id}", response_model=RepositoryDetailResponse)
def get_repository(
    repo_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> RepositoryDetailResponse:
    """Fetch repository metadata along with its latest indexing job."""
    repo = _get_repo_or_404(db, repo_id)
    latest_job = _get_latest_job(db, repo.id)
    return RepositoryDetailResponse(
        **RepositoryResponse.model_validate(repo).model_dump(),
        latest_job=IndexingJobResponse.model_validate(latest_job) if latest_job else None,
    )


@router.get("/{repo_id}/status", response_model=RepositoryStatusResponse)
def get_repository_status(
    repo_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> RepositoryStatusResponse:
    """Lightweight polling endpoint for live repository indexing progress."""
    repo = _get_repo_or_404(db, repo_id)
    latest_job = _get_latest_job(db, repo.id)
    return RepositoryStatusResponse(
        repository_id=repo.id,
        name=repo.name,
        status=repo.status,
        status_message=repo.status_message,
        file_count=repo.file_count,
        chunk_count=repo.chunk_count,
        last_commit_sha=repo.last_commit_sha,
        last_indexed_at=repo.last_indexed_at,
        latest_job=IndexingJobResponse.model_validate(latest_job) if latest_job else None,
    )


@router.post(
    "/{repo_id}/reindex",
    response_model=IndexingJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_reindex(
    repo_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    force: bool = Query(default=False, description="Rebuild all chunks from scratch"),
    db: Session = Depends(get_db),
    dispatcher: Callable[..., None] = Depends(get_indexing_dispatcher),
) -> IndexingJobResponse:
    """Trigger incremental (or forced full) re-indexing for a connected repository."""
    repo = _get_repo_or_404(db, repo_id)
    if is_repo_indexing_locked(repo.id) or repo.status in {"cloning", "indexing"}:
        raise ConflictError("An indexing job is already in progress for this repository.")

    job = IndexingJob(
        id=uuid.uuid4(),
        repository_id=repo.id,
        job_type="full" if force else "incremental",
        status="queued",
    )
    repo.status = "pending"
    repo.status_message = "Queued for full re-indexing..." if force else "Queued for re-indexing..."
    db.add(job)
    db.commit()
    db.refresh(job)

    background_tasks.add_task(dispatcher, repo.id, job.id, force_full=force)
    return IndexingJobResponse.model_validate(job)


@router.delete("/{repo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_repository(
    repo_id: uuid.UUID,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Remove repository metadata, PostgreSQL chunks, Qdrant vectors, and cloned files."""
    repo = _get_repo_or_404(db, repo_id)
    if is_repo_indexing_locked(repo.id):
        raise ConflictError("Cannot delete a repository while an indexing job is running.")

    try:
        qdrant = get_qdrant_client()
        delete_repository_vectors(qdrant, settings.qdrant_collection, repo.id)
    except Exception as exc:
        logger.warning("Failed to clean up Qdrant vectors for repo %s: %s", repo.id, exc)

    if repo.local_path:
        try:
            remove_repo_directory(Path(repo.local_path), settings.repos_storage_path)
        except Exception as exc:
            logger.warning("Failed to remove cloned directory for repo %s: %s", repo.id, exc)

    db.delete(repo)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{repo_id}/files", response_model=RepoFileListResponse)
def list_repository_files(
    repo_id: uuid.UUID,
    language: str | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> RepoFileListResponse:
    """List indexed files and their extracted Tree-sitter AST symbols."""
    repo = _get_repo_or_404(db, repo_id)

    stmt = select(RepoFile).where(RepoFile.repository_id == repo.id).order_by(RepoFile.file_path)
    if language:
        stmt = stmt.where(RepoFile.language == language.lower())
    if search:
        stmt = stmt.where(RepoFile.file_path.ilike(f"%{search.strip()}%"))

    files = list(db.scalars(stmt))
    file_ids = [f.id for f in files]

    symbols_by_file: dict[uuid.UUID, list[SymbolSummary]] = defaultdict(list)
    if file_ids:
        chunk_rows = db.execute(
            select(
                CodeChunk.file_id,
                CodeChunk.symbol_name,
                CodeChunk.symbol_type,
                CodeChunk.parent_symbol,
                CodeChunk.start_line,
                CodeChunk.end_line,
            )
            .where(CodeChunk.file_id.in_(file_ids), CodeChunk.symbol_name.is_not(None))
            .order_by(CodeChunk.start_line, CodeChunk.end_line)
        ).all()

        seen_symbols: dict[uuid.UUID, set[tuple[str, str | None, str]]] = defaultdict(set)
        for file_id, sym_name, sym_type, parent_sym, start_line, end_line in chunk_rows:
            if not sym_name:
                continue
            dedup_key = (sym_name, parent_sym, sym_type)
            if dedup_key in seen_symbols[file_id]:
                continue
            seen_symbols[file_id].add(dedup_key)
            symbols_by_file[file_id].append(
                SymbolSummary(
                    symbol_name=sym_name,
                    symbol_type=sym_type,
                    parent_symbol=parent_sym,
                    start_line=start_line,
                    end_line=end_line,
                )
            )

    return RepoFileListResponse(
        repository_id=repo.id,
        total_files=len(files),
        files=[
            RepoFileResponse(
                id=f.id,
                file_path=f.file_path,
                language=f.language,
                size_bytes=f.size_bytes,
                line_count=f.line_count,
                symbols=symbols_by_file.get(f.id, []),
            )
            for f in files
        ],
    )


@router.get("/{repo_id}/files/content", response_model=FileContentResponse)
def get_file_content(
    repo_id: uuid.UUID,
    path: str = Query(..., min_length=1, description="Repository-relative file path"),
    start_line: int | None = Query(default=None, ge=1),
    end_line: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> FileContentResponse:
    """Return exact source code lines for an indexed file (used for citation & study previews)."""
    repo = _get_repo_or_404(db, repo_id)
    if start_line is not None and end_line is not None and end_line < start_line:
        raise ValidationError("end_line must be greater than or equal to start_line.")

    repo_file = db.scalar(
        select(RepoFile).where(
            RepoFile.repository_id == repo.id,
            RepoFile.file_path == path,
        )
    )
    if repo_file is None:
        raise NotFoundError(f"Indexed file '{path}' not found in repository '{repo.name}'.")

    full_text: str | None = None
    if repo.local_path:
        repo_root = Path(repo.local_path)
        if repo_root.is_dir():
            safe_file = ensure_safe_subpath(repo_root, repo_file.file_path)
            if safe_file.is_file():
                full_text = safe_file.read_text(encoding="utf-8", errors="replace")

    if full_text is None:
        chunks = list(
            db.scalars(
                select(CodeChunk)
                .where(CodeChunk.file_id == repo_file.id)
                .order_by(CodeChunk.start_line, CodeChunk.end_line)
            )
        )
        full_text = "\n".join(c.content for c in chunks)

    lines = full_text.splitlines()
    total_lines = len(lines)
    eff_start = max(1, start_line or 1)
    eff_end = min(total_lines, end_line or total_lines) if total_lines > 0 else 1
    if total_lines > 0 and eff_start > total_lines:
        raise ValidationError(f"start_line {eff_start} exceeds file length ({total_lines} lines).")

    sliced = "\n".join(lines[eff_start - 1 : eff_end]) if total_lines > 0 else ""

    return FileContentResponse(
        repository_id=repo.id,
        file_path=repo_file.file_path,
        language=repo_file.language,
        start_line=eff_start,
        end_line=eff_end,
        total_lines=total_lines,
        content=sliced,
    )
