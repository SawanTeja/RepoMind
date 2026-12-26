"""FastAPI application factory and global middleware/error handlers."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.graph import checkpointer_manager
from app.api.chat import router as chat_router
from app.api.health import router as health_router
from app.api.repositories import router as repositories_router
from app.api.retrieval import router as retrieval_router
from app.api.study import router as study_router
from app.core.config import get_settings
from app.core.exceptions import RepoMindError
from app.core.logging import configure_logging
from app.db.qdrant import ensure_qdrant_collection

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Handle application startup and shutdown lifecycle."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info(
        "Starting %s (env=%s, llm_provider=%s)",
        settings.app_name,
        settings.app_env,
        settings.llm_provider,
    )
    if settings.app_env != "test":
        try:
            ensure_qdrant_collection(settings=settings)
        except Exception as exc:
            logger.warning("Qdrant collection bootstrap skipped during startup: %s", exc)
        try:
            checkpointer_manager.initialize(settings=settings)
        except Exception as exc:
            logger.warning("LangGraph PostgresSaver bootstrap skipped during startup: %s", exc)
    yield
    checkpointer_manager.close()
    logger.info("Shutting down %s", settings.app_name)


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()
    configure_logging(settings.log_level)

    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="AI-Powered Codebase Assistant & Study Tool using RAG and LangGraph",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(RepoMindError)
    async def handle_repomind_error(_request: Request, exc: RepoMindError) -> JSONResponse:
        logger.warning("Application error [%s]: %s", exc.error_code, exc.message)
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.error_code, "detail": exc.message},
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"error": "internal_error", "detail": "An unexpected internal error occurred."},
        )

    application.include_router(health_router)
    application.include_router(repositories_router)
    application.include_router(retrieval_router)
    application.include_router(chat_router)
    application.include_router(study_router)
    return application


app = create_app()
