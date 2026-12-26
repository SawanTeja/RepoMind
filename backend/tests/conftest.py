"""Shared pytest fixtures for RepoMind backend tests."""

import os

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


@pytest.fixture(autouse=True)
def _reset_settings_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure tests run in 'test' environment with fresh settings cache."""
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client() -> TestClient:
    """Return a FastAPI TestClient using a freshly configured test app."""
    os.environ.setdefault("APP_ENV", "test")
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
