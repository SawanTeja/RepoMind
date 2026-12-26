"""Application exception hierarchy mapped to clean HTTP errors."""


class RepoMindError(Exception):
    """Base application exception."""

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code


class ValidationError(RepoMindError):
    """Raised when user input violates domain or security rules."""

    status_code = 422
    error_code = "validation_error"


class NotFoundError(RepoMindError):
    """Raised when a requested resource does not exist."""

    status_code = 404
    error_code = "not_found"


class ConflictError(RepoMindError):
    """Raised on duplicate resources or concurrent conflicting operations."""

    status_code = 409
    error_code = "conflict"


class ConfigurationError(RepoMindError):
    """Raised when required runtime configuration or credentials are missing."""

    status_code = 500
    error_code = "configuration_error"


class ExternalServiceError(RepoMindError):
    """Raised when an upstream service (GitHub, LLM API, Qdrant) fails."""

    status_code = 502
    error_code = "external_service_error"
