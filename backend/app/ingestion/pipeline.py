"""Full and incremental repository indexing pipeline writing to PostgreSQL and Qdrant."""

import logging
import threading
import uuid
from collections import Counter
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import ConflictError, NotFoundError
from app.db.models import CodeChunk, IndexingJob, RepoFile, Repository, utcnow
from app.db.qdrant import ensure_qdrant_collection, get_qdrant_client
from app.db.session import get_session_factory
from app.ingestion.embeddings import EmbeddingService, get_embedding_service
from app.ingestion.filters import DiscoveredFile, discover_repository_files
from app.ingestion.git_client import clone_or_update_repo
from app.ingestion.parser import ParsedChunk, parse_file_to_chunks

logger = logging.getLogger(__name__)

_LOCKS_GUARD = threading.Lock()
_REPO_LOCKS: dict[uuid.UUID, threading.Lock] = {}
EMBED_BATCH_SIZE = 64


def acquire_repo_lock(repo_id: uuid.UUID) -> threading.Lock:
    """Return the per-repository threading lock."""
    with _LOCKS_GUARD:
        lock = _REPO_LOCKS.get(repo_id)
        if lock is None:
            lock = threading.Lock()
            _REPO_LOCKS[repo_id] = lock
        return lock


def is_repo_indexing_locked(repo_id: uuid.UUID) -> bool:
    """Return True if an indexing job is currently running for repo_id."""
    return acquire_repo_lock(repo_id).locked()


def delete_repository_vectors(
    qdrant: QdrantClient,
    collection_name: str,
    repository_id: uuid.UUID,
) -> None:
    """Delete all Qdrant points belonging to a repository."""
    if not qdrant.collection_exists(collection_name):
        return
    qdrant.delete(
        collection_name=collection_name,
        points_selector=qmodels.FilterSelector(
            filter=qmodels.Filter(
                must=[
                    qmodels.FieldCondition(
                        key="repository_id",
                        match=qmodels.MatchValue(value=str(repository_id)),
                    )
                ]
            )
        ),
        wait=True,
    )


def delete_file_vectors(
    qdrant: QdrantClient,
    collection_name: str,
    file_ids: list[uuid.UUID],
) -> None:
    """Delete Qdrant points belonging to specific file IDs."""
    if not file_ids or not qdrant.collection_exists(collection_name):
        return
    qdrant.delete(
        collection_name=collection_name,
        points_selector=qmodels.FilterSelector(
            filter=qmodels.Filter(
                must=[
                    qmodels.FieldCondition(
                        key="file_id",
                        match=qmodels.MatchAny(any=[str(fid) for fid in file_ids]),
                    )
                ]
            )
        ),
        wait=True,
    )


class IndexingPipeline:
    """Coordinates safe git sync, SHA-256 diffing, Tree-sitter parsing, embedding, and storage."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        embedding_service: EmbeddingService | None = None,
        qdrant_client: QdrantClient | None = None,
        allow_local_origin: bool = False,
    ) -> None:
        self.settings = settings or get_settings()
        self.embedding_service = embedding_service or get_embedding_service()
        self.qdrant = qdrant_client or get_qdrant_client()
        self.allow_local_origin = allow_local_origin

    def _repo_dir(self, repo: Repository) -> Path:
        return self.settings.repos_storage_path / str(repo.id)

    def _upsert_chunk_batch(
        self,
        session: Session,
        *,
        repo_id: uuid.UUID,
        pending: list[tuple[uuid.UUID, ParsedChunk]],
    ) -> int:
        if not pending:
            return 0

        texts = [parsed.format_for_embedding() for _, parsed in pending]
        vectors = self.embedding_service.embed_documents(texts)

        db_chunks: list[CodeChunk] = []
        points: list[qmodels.PointStruct] = []

        for (file_id, parsed), vector in zip(pending, vectors, strict=True):
            chunk_id = uuid.uuid4()
            db_chunks.append(
                CodeChunk(
                    id=chunk_id,
                    repository_id=repo_id,
                    file_id=file_id,
                    file_path=parsed.file_path,
                    language=parsed.language,
                    symbol_name=parsed.symbol_name,
                    symbol_type=parsed.symbol_type,
                    parent_symbol=parsed.parent_symbol,
                    start_line=parsed.start_line,
                    end_line=parsed.end_line,
                    content=parsed.content,
                    searchable_text=parsed.searchable_text,
                    token_estimate=parsed.token_estimate,
                )
            )
            points.append(
                qmodels.PointStruct(
                    id=str(chunk_id),
                    vector=vector,
                    payload={
                        "repository_id": str(repo_id),
                        "file_id": str(file_id),
                        "file_path": parsed.file_path,
                        "language": parsed.language,
                        "symbol_name": parsed.symbol_name,
                        "symbol_type": parsed.symbol_type,
                        "parent_symbol": parsed.parent_symbol,
                        "start_line": parsed.start_line,
                        "end_line": parsed.end_line,
                    },
                )
            )

        session.add_all(db_chunks)
        session.flush()
        self.qdrant.upsert(
            collection_name=self.settings.qdrant_collection,
            points=points,
            wait=True,
        )
        return len(db_chunks)

    def run_indexing_job(
        self,
        session: Session,
        repo_id: uuid.UUID,
        job_id: uuid.UUID,
        *,
        force_full: bool = False,
    ) -> IndexingJob:
        """Execute a full or incremental indexing job inside a per-repo lock."""
        lock = acquire_repo_lock(repo_id)
        if not lock.acquire(blocking=False):
            raise ConflictError("An indexing job is already running for this repository.")

        try:
            return self._execute_locked(session, repo_id, job_id, force_full=force_full)
        finally:
            lock.release()

    def _execute_locked(
        self,
        session: Session,
        repo_id: uuid.UUID,
        job_id: uuid.UUID,
        *,
        force_full: bool,
    ) -> IndexingJob:
        repo = session.get(Repository, repo_id)
        if repo is None:
            raise NotFoundError(f"Repository {repo_id} not found.")
        job = session.get(IndexingJob, job_id)
        if job is None:
            raise NotFoundError(f"Indexing job {job_id} not found.")

        try:
            job.status = "running"
            job.started_at = utcnow()
            repo.status = "cloning"
            repo.status_message = "Cloning or fetching repository from GitHub..."
            session.commit()

            sync_result = clone_or_update_repo(
                repo.url,
                self._repo_dir(repo),
                timeout_seconds=self.settings.git_clone_timeout_seconds,
                allow_local_origin=self.allow_local_origin,
            )

            repo.default_branch = sync_result.default_branch
            repo.local_path = str(sync_result.local_path)
            job.commit_sha = sync_result.commit_sha

            if (
                not force_full
                and repo.last_commit_sha == sync_result.commit_sha
                and repo.file_count > 0
            ):
                repo.status = "ready"
                repo.status_message = "Repository is already up to date."
                repo.last_indexed_at = utcnow()
                job.status = "completed"
                job.completed_at = utcnow()
                session.commit()
                logger.info(
                    "Incremental re-index no-op for %s at commit %s",
                    repo.name,
                    sync_result.commit_sha[:8],
                )
                return job

            repo.status = "indexing"
            repo.status_message = "Scanning files and computing incremental diff..."
            session.commit()

            ensure_qdrant_collection(client=self.qdrant, settings=self.settings)

            discovered = discover_repository_files(
                sync_result.local_path,
                max_file_size_bytes=self.settings.max_file_size_bytes,
                max_repo_files=self.settings.max_repo_files,
            )
            discovered_by_path: dict[str, DiscoveredFile] = {
                item.relative_path: item for item in discovered
            }

            existing_rows = list(
                session.scalars(select(RepoFile).where(RepoFile.repository_id == repo.id))
            )
            existing_by_path: dict[str, RepoFile] = {row.file_path: row for row in existing_rows}

            if force_full:
                deleted_rows = existing_rows
                added_files = discovered
                modified_pairs: list[tuple[RepoFile, DiscoveredFile]] = []
            else:
                deleted_rows = [
                    row for path, row in existing_by_path.items() if path not in discovered_by_path
                ]
                added_files = [
                    item
                    for path, item in discovered_by_path.items()
                    if path not in existing_by_path
                ]
                modified_pairs = [
                    (existing_by_path[path], item)
                    for path, item in discovered_by_path.items()
                    if path in existing_by_path
                    and existing_by_path[path].content_hash != item.content_hash
                ]

            job.total_files = len(discovered)
            job.added_files = len(added_files)
            job.modified_files = len(modified_pairs)
            job.deleted_files = len(deleted_rows)
            session.commit()

            chunks_deleted = 0
            if force_full:
                chunks_deleted = (
                    session.scalar(
                        select(func.count(CodeChunk.id)).where(CodeChunk.repository_id == repo.id)
                    )
                    or 0
                )
                delete_repository_vectors(self.qdrant, self.settings.qdrant_collection, repo.id)
                session.execute(delete(RepoFile).where(RepoFile.repository_id == repo.id))
                session.commit()
            else:
                if deleted_rows:
                    del_ids = [row.id for row in deleted_rows]
                    chunks_deleted += (
                        session.scalar(
                            select(func.count(CodeChunk.id)).where(CodeChunk.file_id.in_(del_ids))
                        )
                        or 0
                    )
                    delete_file_vectors(self.qdrant, self.settings.qdrant_collection, del_ids)
                    session.execute(delete(RepoFile).where(RepoFile.id.in_(del_ids)))

                if modified_pairs:
                    mod_ids = [existing_row.id for existing_row, _ in modified_pairs]
                    chunks_deleted += (
                        session.scalar(
                            select(func.count(CodeChunk.id)).where(CodeChunk.file_id.in_(mod_ids))
                        )
                        or 0
                    )
                    delete_file_vectors(self.qdrant, self.settings.qdrant_collection, mod_ids)
                    session.execute(delete(CodeChunk).where(CodeChunk.file_id.in_(mod_ids)))

                if deleted_rows or modified_pairs:
                    session.commit()

            job.chunks_deleted = chunks_deleted
            unchanged_count = len(discovered) - len(added_files) - len(modified_pairs)
            job.processed_files = unchanged_count

            # Prepare file records and parse changed files in batches.
            files_to_index: list[tuple[RepoFile, DiscoveredFile]] = []
            for item in added_files:
                new_file = RepoFile(
                    id=uuid.uuid4(),
                    repository_id=repo.id,
                    file_path=item.relative_path,
                    language=item.language,
                    content_hash=item.content_hash,
                    size_bytes=item.size_bytes,
                    line_count=item.line_count,
                )
                session.add(new_file)
                files_to_index.append((new_file, item))

            for existing_row, item in modified_pairs:
                existing_row.language = item.language
                existing_row.content_hash = item.content_hash
                existing_row.size_bytes = item.size_bytes
                existing_row.line_count = item.line_count
                existing_row.updated_at = utcnow()
                files_to_index.append((existing_row, item))

            if files_to_index:
                session.flush()

            pending_chunks: list[tuple[uuid.UUID, ParsedChunk]] = []
            chunks_upserted = 0

            for file_row, discovered_file in files_to_index:
                parsed_chunks = parse_file_to_chunks(
                    discovered_file.relative_path,
                    discovered_file.language,
                    discovered_file.content,
                )
                for parsed in parsed_chunks:
                    pending_chunks.append((file_row.id, parsed))

                job.processed_files += 1
                if len(pending_chunks) >= EMBED_BATCH_SIZE:
                    chunks_upserted += self._upsert_chunk_batch(
                        session, repo_id=repo.id, pending=pending_chunks
                    )
                    job.chunks_upserted = chunks_upserted
                    repo.status_message = (
                        f"Indexed {job.processed_files}/{job.total_files} files "
                        f"({chunks_upserted} chunks)..."
                    )
                    session.commit()
                    pending_chunks.clear()

            if pending_chunks:
                chunks_upserted += self._upsert_chunk_batch(
                    session, repo_id=repo.id, pending=pending_chunks
                )
                job.chunks_upserted = chunks_upserted
                pending_chunks.clear()

            # Refresh aggregate statistics directly from PostgreSQL.
            all_files = list(
                session.scalars(select(RepoFile).where(RepoFile.repository_id == repo.id))
            )
            lang_counts = Counter(f.language for f in all_files)
            total_chunks = (
                session.scalar(
                    select(func.count(CodeChunk.id)).where(CodeChunk.repository_id == repo.id)
                )
                or 0
            )

            repo.file_count = len(all_files)
            repo.chunk_count = int(total_chunks)
            repo.languages = dict(sorted(lang_counts.items(), key=lambda kv: (-kv[1], kv[0])))
            repo.last_commit_sha = sync_result.commit_sha
            repo.last_indexed_at = utcnow()
            repo.status = "ready"
            repo.status_message = (
                f"Indexed {repo.file_count} files and {repo.chunk_count} chunks "
                f"(commit {sync_result.commit_sha[:8]})."
            )

            job.status = "completed"
            job.chunks_upserted = chunks_upserted
            job.completed_at = utcnow()
            session.commit()

            logger.info(
                "Completed %s indexing for %s: +%d ~%d -%d files, +%d -%d chunks",
                job.job_type,
                repo.name,
                job.added_files,
                job.modified_files,
                job.deleted_files,
                job.chunks_upserted,
                job.chunks_deleted,
            )
            return job

        except Exception as exc:
            logger.exception("Indexing failed for repository %s: %s", repo_id, exc)
            session.rollback()
            repo = session.get(Repository, repo_id)
            job = session.get(IndexingJob, job_id)
            if repo is not None:
                repo.status = "failed"
                repo.status_message = str(exc)[:500]
            if job is not None:
                job.status = "failed"
                job.error_message = str(exc)[:1000]
                job.completed_at = utcnow()
            session.commit()
            if job is not None:
                return job
            raise


def run_indexing_in_background(
    repo_id: uuid.UUID,
    job_id: uuid.UUID,
    *,
    force_full: bool = False,
) -> None:
    """Entrypoint invoked by FastAPI BackgroundTasks with a dedicated DB session."""
    session = get_session_factory()()
    try:
        pipeline = IndexingPipeline()
        pipeline.run_indexing_job(session, repo_id, job_id, force_full=force_full)
    except ConflictError:
        logger.warning("Skipped duplicate background indexing task for repo %s", repo_id)
    finally:
        session.close()
