"""Factory for instantiating the configured LLM provider."""

from app.core.config import Settings, get_settings
from app.core.exceptions import ConfigurationError
from app.llm.base import BaseLLMProvider
from app.llm.gemini import GeminiLLMProvider
from app.llm.mock import MockLLMProvider
from app.llm.openai_provider import OpenAILLMProvider


def create_llm_provider(settings: Settings | None = None) -> BaseLLMProvider:
    """Instantiate the LLM provider specified by settings.llm_provider."""
    cfg = settings or get_settings()

    if cfg.llm_provider == "gemini":
        return GeminiLLMProvider(
            api_key=cfg.gemini_api_key,
            model_name=cfg.gemini_model,
            default_temperature=cfg.llm_temperature,
        )
    if cfg.llm_provider == "openai":
        return OpenAILLMProvider(
            api_key=cfg.openai_api_key,
            model_name=cfg.openai_model,
            default_temperature=cfg.llm_temperature,
            timeout_seconds=cfg.llm_timeout_seconds,
        )
    if cfg.llm_provider == "mock":
        return MockLLMProvider(default_temperature=cfg.llm_temperature)

    raise ConfigurationError(f"Unsupported LLM_PROVIDER: {cfg.llm_provider}")
