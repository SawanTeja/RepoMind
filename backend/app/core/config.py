"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration for RepoMind."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "RepoMind"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # PostgreSQL
    database_url: str = (
        "postgresql+psycopg://repomind:repomind_dev_password@localhost:5432/repomind"
    )

    # Qdrant
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "repomind_chunks"

    # LLM provider
    llm_provider: Literal["gemini", "openai", "mock"] = "gemini"
    llm_temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    llm_timeout_seconds: int = Field(default=60, ge=5, le=300)

    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"

    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"

    # Embeddings & reranking (BGE)
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dimension: int = Field(default=384, ge=64, le=4096)
    reranker_model: str = "BAAI/bge-reranker-base"
    model_cache_dir: str = "./.cache/models"

    # Ingestion guardrails
    repos_storage_dir: str = "./data/repos"
    max_file_size_bytes: int = Field(default=524_288, ge=1024)
    max_repo_files: int = Field(default=5000, ge=10)
    git_clone_timeout_seconds: int = Field(default=120, ge=10, le=600)

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def repos_storage_path(self) -> Path:
        return Path(self.repos_storage_dir).resolve()

    @property
    def model_cache_path(self) -> Path:
        return Path(self.model_cache_dir).resolve()

    @property
    def psycopg_database_url(self) -> str:
        """Return a raw postgresql:// URI suitable for psycopg/LangGraph checkpointer."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
