"""Health check endpoint for monitoring service dependencies."""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.db.qdrant import check_qdrant_health
from app.db.session import check_postgres_health

router = APIRouter(prefix="/api", tags=["system"])


class DependencyStatus(BaseModel):
    status: Literal["ok", "error"]
    detail: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    app_name: str
    app_env: str
    llm_provider: str
    embedding_model: str
    reranker_model: str
    services: dict[str, DependencyStatus]


def check_postgres() -> DependencyStatus:
    ok, detail = check_postgres_health()
    return DependencyStatus(status="ok" if ok else "error", detail=detail)


def check_qdrant() -> DependencyStatus:
    ok, detail = check_qdrant_health()
    return DependencyStatus(status="ok" if ok else "error", detail=detail)


@router.get("/health", response_model=HealthResponse)
def get_health(
    settings: Settings = Depends(get_settings),
    postgres_status: DependencyStatus = Depends(check_postgres),
    qdrant_status: DependencyStatus = Depends(check_qdrant),
) -> HealthResponse:
    """Return overall application health and downstream service connectivity."""
    services = {
        "postgres": postgres_status,
        "qdrant": qdrant_status,
    }
    overall: Literal["ok", "degraded"] = (
        "ok" if all(svc.status == "ok" for svc in services.values()) else "degraded"
    )
    return HealthResponse(
        status=overall,
        app_name=settings.app_name,
        app_env=settings.app_env,
        llm_provider=settings.llm_provider,
        embedding_model=settings.embedding_model,
        reranker_model=settings.reranker_model,
        services=services,
    )
