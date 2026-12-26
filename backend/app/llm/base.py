"""Base LLM provider protocol and structured JSON output helpers."""

import json
import logging
import re
from abc import ABC, abstractmethod
from typing import Literal, TypeVar

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from app.core.exceptions import ExternalServiceError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)


class ChatMessage(BaseModel):
    """Provider-agnostic chat message."""

    role: Literal["system", "user", "assistant"]
    content: str


class LLMResponse(BaseModel):
    """Normalized LLM completion payload."""

    content: str
    model: str
    provider: str
    usage: dict[str, int] = {}


def extract_json_payload(raw_text: str) -> str:
    """Strip optional markdown code fences around a JSON response."""
    text = raw_text.strip()
    match = _CODE_FENCE_RE.match(text)
    if match:
        return match.group(1).strip()
    return text


class BaseLLMProvider(ABC):
    """Abstract provider interface implemented by Gemini, OpenAI, and Mock adapters."""

    provider_name: str
    model_name: str

    def __init__(self, *, model_name: str, default_temperature: float = 0.2) -> None:
        self.model_name = model_name
        self.default_temperature = default_temperature

    @abstractmethod
    def generate(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """Generate a plain-text or markdown completion."""

    @abstractmethod
    def _generate_json(
        self,
        messages: list[ChatMessage],
        schema: dict,
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """Generate a raw JSON string completion adhering to the target JSON schema."""

    def generate_structured(
        self,
        messages: list[ChatMessage],
        response_model: type[T],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        retries: int = 1,
    ) -> T:
        """Generate and validate a Pydantic-typed structured response with repair retry."""
        schema = response_model.model_json_schema()
        schema_prompt = (
            "Return ONLY valid JSON matching this JSON Schema "
            "(no markdown fences, no extra text):\n"
            f"{json.dumps(schema)}"
        )
        working_messages = [
            *messages,
            ChatMessage(role="system", content=schema_prompt),
        ]

        last_error: Exception | None = None
        for attempt in range(retries + 1):
            response = self._generate_json(
                working_messages,
                schema,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            cleaned = extract_json_payload(response.content)
            try:
                return response_model.model_validate_json(cleaned)
            except (PydanticValidationError, ValueError) as exc:
                last_error = exc
                logger.warning(
                    "Structured output validation failed "
                    "(provider=%s, model=%s, attempt=%d/%d): %s",
                    self.provider_name,
                    self.model_name,
                    attempt + 1,
                    retries + 1,
                    exc,
                )
                if attempt < retries:
                    working_messages = [
                        *working_messages,
                        ChatMessage(role="assistant", content=response.content),
                        ChatMessage(
                            role="user",
                            content=(
                                "Your previous JSON response failed schema validation with error:\n"
                                f"{exc}\n"
                                "Return ONLY corrected valid JSON matching the schema."
                            ),
                        ),
                    ]

        raise ExternalServiceError(
            f"LLM failed to produce valid {response_model.__name__} JSON: {last_error}"
        )
