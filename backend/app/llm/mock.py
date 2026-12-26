"""Deterministic mock LLM provider for offline development and automated testing."""

from collections import deque
from collections.abc import Callable

from app.llm.base import BaseLLMProvider, ChatMessage, LLMResponse


class MockLLMProvider(BaseLLMProvider):
    """Queue- or handler-driven deterministic LLM provider."""

    provider_name = "mock"

    def __init__(
        self,
        *,
        responses: list[str] | None = None,
        handler: Callable[[list[ChatMessage], dict | None], str] | None = None,
        model_name: str = "mock-llm",
        default_temperature: float = 0.0,
    ) -> None:
        super().__init__(model_name=model_name, default_temperature=default_temperature)
        self._responses: deque[str] = deque(responses or [])
        self._handler = handler
        self.calls: list[list[ChatMessage]] = []

    def _next_content(self, messages: list[ChatMessage], schema: dict | None = None) -> str:
        self.calls.append(messages)
        if self._handler is not None:
            return self._handler(messages, schema)
        if self._responses:
            return self._responses.popleft()
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        return f"[mock response] {last_user[:120]}"

    def generate(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        return LLMResponse(
            content=self._next_content(messages, None),
            model=self.model_name,
            provider=self.provider_name,
            usage={"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        )

    def _generate_json(
        self,
        messages: list[ChatMessage],
        schema: dict,
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        return LLMResponse(
            content=self._next_content(messages, schema),
            model=self.model_name,
            provider=self.provider_name,
            usage={"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        )
