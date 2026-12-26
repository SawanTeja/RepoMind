"""Google Gemini LLM provider powered by the official google-genai SDK."""

from google import genai
from google.genai import types as genai_types

from app.core.exceptions import ConfigurationError, ExternalServiceError
from app.llm.base import BaseLLMProvider, ChatMessage, LLMResponse

_PLACEHOLDER_KEYS = {"", "your_gemini_api_key_here", "changeme"}


class GeminiLLMProvider(BaseLLMProvider):
    """LLM adapter using Google Gemini models via google-genai."""

    provider_name = "gemini"

    def __init__(
        self,
        *,
        api_key: str | None,
        model_name: str = "gemini-2.5-flash",
        default_temperature: float = 0.2,
    ) -> None:
        super().__init__(model_name=model_name, default_temperature=default_temperature)
        cleaned_key = (api_key or "").strip()
        if cleaned_key.lower() in _PLACEHOLDER_KEYS:
            raise ConfigurationError(
                "GEMINI_API_KEY must be set to a valid API key when LLM_PROVIDER=gemini."
            )
        self._client = genai.Client(api_key=cleaned_key)

    @staticmethod
    def _split_messages(
        messages: list[ChatMessage],
    ) -> tuple[str | None, list[genai_types.Content]]:
        system_parts: list[str] = []
        contents: list[genai_types.Content] = []
        for msg in messages:
            if msg.role == "system":
                system_parts.append(msg.content)
            else:
                role = "model" if msg.role == "assistant" else "user"
                contents.append(
                    genai_types.Content(
                        role=role,
                        parts=[genai_types.Part.from_text(text=msg.content)],
                    )
                )
        system_instruction = "\n\n".join(system_parts) if system_parts else None
        return system_instruction, contents

    def _call_gemini(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        system_instruction, contents = self._split_messages(messages)
        config_kwargs: dict = {
            "temperature": self.default_temperature if temperature is None else temperature,
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        if max_tokens is not None:
            config_kwargs["max_output_tokens"] = max_tokens
        if json_mode:
            config_kwargs["response_mime_type"] = "application/json"

        try:
            response = self._client.models.generate_content(
                model=self.model_name,
                contents=contents,
                config=genai_types.GenerateContentConfig(**config_kwargs),
            )
        except Exception as exc:
            raise ExternalServiceError(f"Gemini API call failed: {exc}") from exc

        text = response.text or ""
        usage: dict[str, int] = {}
        if response.usage_metadata:
            usage = {
                "prompt_tokens": int(response.usage_metadata.prompt_token_count or 0),
                "completion_tokens": int(response.usage_metadata.candidates_token_count or 0),
                "total_tokens": int(response.usage_metadata.total_token_count or 0),
            }

        return LLMResponse(
            content=text,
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
        return self._call_gemini(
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
        return self._call_gemini(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=True,
        )
