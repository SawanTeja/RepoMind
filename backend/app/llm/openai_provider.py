"""OpenAI LLM provider powered by the official openai SDK."""

from openai import OpenAI

from app.core.exceptions import ConfigurationError, ExternalServiceError
from app.llm.base import BaseLLMProvider, ChatMessage, LLMResponse

_PLACEHOLDER_KEYS = {"", "your_openai_api_key_here", "changeme"}


class OpenAILLMProvider(BaseLLMProvider):
    """LLM adapter using OpenAI Chat Completions."""

    provider_name = "openai"

    def __init__(
        self,
        *,
        api_key: str | None,
        model_name: str = "gpt-4o-mini",
        default_temperature: float = 0.2,
        timeout_seconds: int = 60,
    ) -> None:
        super().__init__(model_name=model_name, default_temperature=default_temperature)
        cleaned_key = (api_key or "").strip()
        if cleaned_key.lower() in _PLACEHOLDER_KEYS:
            raise ConfigurationError(
                "OPENAI_API_KEY must be set to a valid API key when LLM_PROVIDER=openai."
            )
        self._client = OpenAI(api_key=cleaned_key, timeout=float(timeout_seconds))

    def _call_openai(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        payload_messages = [{"role": m.role, "content": m.content} for m in messages]
        kwargs: dict = {
            "model": self.model_name,
            "messages": payload_messages,
            "temperature": self.default_temperature if temperature is None else temperature,
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            completion = self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            raise ExternalServiceError(f"OpenAI API call failed: {exc}") from exc

        content = completion.choices[0].message.content or "" if completion.choices else ""
        usage: dict[str, int] = {}
        if completion.usage:
            usage = {
                "prompt_tokens": int(completion.usage.prompt_tokens or 0),
                "completion_tokens": int(completion.usage.completion_tokens or 0),
                "total_tokens": int(completion.usage.total_tokens or 0),
            }

        return LLMResponse(
            content=content,
            model=self.model_name,
            provider=self.provider_name,
            usage=usage,
        )

    def generate(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        return self._call_openai(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=False,
        )

    def _generate_json(
        self,
        messages: list[ChatMessage],
        schema: dict,
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        return self._call_openai(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=True,
        )
