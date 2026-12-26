"""Pydantic schemas for repository management, indexing status, and code browsing."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RepositoryCreateRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=300, description="Public GitHub repository URL")


class IndexingJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    job_type: str
    status: str
    total_files: int
    processed_files: int
    added_files: int
    modified_files: int
    deleted_files: int
    chunks_upserted: int
    chunks_deleted: int
    commit_sha: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class RepositoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    url: str
    name: str
    default_branch: str | None = None
    status: str
    status_message: str | None = None
    last_commit_sha: str | None = None
    file_count: int
    chunk_count: int
    languages: dict[str, int]
    created_at: datetime
    updated_at: datetime
    last_indexed_at: datetime | None = None


class RepositoryDetailResponse(RepositoryResponse):
    latest_job: IndexingJobResponse | None = None


class RepositoryStatusResponse(BaseModel):
    repository_id: uuid.UUID
    name: str
    status: str
    status_message: str | None = None
    file_count: int
    chunk_count: int
    last_commit_sha: str | None = None
    last_indexed_at: datetime | None = None
    latest_job: IndexingJobResponse | None = None


class SymbolSummary(BaseModel):
    symbol_name: str
    symbol_type: str
    parent_symbol: str | None = None
    start_line: int
    end_line: int


class RepoFileResponse(BaseModel):
    id: uuid.UUID
    file_path: str
    language: str
    size_bytes: int
    line_count: int
    symbols: list[SymbolSummary] = Field(default_factory=list)


class RepoFileListResponse(BaseModel):
    repository_id: uuid.UUID
    total_files: int
    files: list[RepoFileResponse]


class FileContentResponse(BaseModel):
    repository_id: uuid.UUID
    file_path: str
    language: str
    start_line: int
    end_line: int
    total_lines: int
    content: str
