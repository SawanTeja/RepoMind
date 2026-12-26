"""Phase 1 tests: configuration, LLM provider factory, structured JSON, and health API."""

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api.health import DependencyStatus, check_postgres, check_qdrant
from app.core.config import Settings
from app.core.exceptions import ConfigurationError, ExternalServiceError, NotFoundError
from app.llm import ChatMessage, MockLLMProvider, create_llm_provider
from app.llm.gemini import GeminiLLMProvider
from app.llm.openai_provider import OpenAILLMProvider
from app.main import create_app


class SampleStructuredOutput(BaseModel):
    label: str
    score: int


def test_settings_helpers_and_defaults() -> None:
    settings = Settings(
        _env_file=None,
        cors_origins="http://localhost:5173, http://127.0.0.1:5173 ",
        database_url="postgresql+psycopg://user:pass@db:5432/repomind",
    )
    assert settings.cors_origins_list == ["http://localhost:5173", "http://127.0.0.1:5173"]
    assert settings.psycopg_database_url == "postgresql://user:pass@db:5432/repomind"
    assert settings.embedding_model == "BAAI/bge-small-en-v1.5"
    assert settings.reranker_model == "BAAI/bge-reranker-base"


def test_llm_factory_creates_mock_gemini_and_openai() -> None:
    mock_provider = create_llm_provider(Settings(_env_file=None, llm_provider="mock"))
    assert isinstance(mock_provider, MockLLMProvider)

    gemini_provider = create_llm_provider(
        Settings(_env_file=None, llm_provider="gemini", gemini_api_key="test-gemini-key")
    )
    assert isinstance(gemini_provider, GeminiLLMProvider)

    openai_provider = create_llm_provider(
        Settings(_env_file=None, llm_provider="openai", openai_api_key="test-openai-key")
    )
    assert isinstance(openai_provider, OpenAILLMProvider)


@pytest.mark.parametrize(
    ("provider", "key_field", "bad_value"),
    [
        ("gemini", "gemini_api_key", None),
        ("gemini", "gemini_api_key", "your_gemini_api_key_here"),
        ("openai", "openai_api_key", ""),
        ("openai", "openai_api_key", "your_openai_api_key_here"),
    ],
)
def test_llm_factory_rejects_missing_or_placeholder_keys(
    provider: str, key_field: str, bad_value: str | None
) -> None:
    settings = Settings(_env_file=None, llm_provider=provider, **{key_field: bad_value})
    with pytest.raises(ConfigurationError):
        create_llm_provider(settings)


def test_structured_output_parses_fenced_json_and_retries_malformed() -> None:
    # First response is invalid JSON; second is valid fenced JSON -> repair succeeds.
    provider = MockLLMProvider(
        responses=[
            "not valid json",
            '```json\n{"label": "code_lookup", "score": 9}\n```',
        ]
    )
    result = provider.generate_structured(
        [ChatMessage(role="user", content="Classify this query")],
        SampleStructuredOutput,
        retries=1,
    )
    assert result == SampleStructuredOutput(label="code_lookup", score=9)
    assert len(provider.calls) == 2


def test_structured_output_raises_after_retries_exhausted() -> None:
    provider = MockLLMProvider(responses=["{bad", "{still bad"])
    with pytest.raises(ExternalServiceError):
        provider.generate_structured(
            [ChatMessage(role="user", content="Classify")],
            SampleStructuredOutput,
            retries=1,
        )


def test_health_endpoint_ok_and_degraded() -> None:
    app = create_app()
    app.dependency_overrides[check_postgres] = lambda: DependencyStatus(status="ok")
    app.dependency_overrides[check_qdrant] = lambda: DependencyStatus(status="ok")

    with TestClient(app) as test_client:
        resp = test_client.get("/api/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["services"]["postgres"]["status"] == "ok"
        assert body["services"]["qdrant"]["status"] == "ok"

    app.dependency_overrides[check_qdrant] = lambda: DependencyStatus(
        status="error", detail="connection refused"
    )
    with TestClient(app) as test_client:
        resp = test_client.get("/api/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "degraded"
        assert body["services"]["qdrant"]["status"] == "error"


def test_custom_exception_handler_formats_error_envelope() -> None:
    app = create_app()

    @app.get("/api/_test-not-found")
    def _raise_not_found() -> None:
        raise NotFoundError("Repository not found")

    with TestClient(app) as test_client:
        resp = test_client.get("/api/_test-not-found")
        assert resp.status_code == 404
        assert resp.json() == {"error": "not_found", "detail": "Repository not found"}
