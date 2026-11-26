import logging
from typing import Any

from app.common.responses.error_response import ErrorPresentation


class ApplicationError(Exception):
    """An expected failure with a stable code.

    `details` holds only fields of the closed `ErrorDetails` model and reaches the client.
    `log_context` holds safe diagnostic values that stay in the server log.
    `presentation` is the `details.type` the client uses unless `details` sets one.
    """

    log_level: int = logging.WARNING
    # Level of the log line when the error answers 5xx; lowered only for an expected,
    # repeating condition (for example a provider that is not configured in development).
    server_error_log_level: int = logging.ERROR
    presentation: ErrorPresentation = ErrorPresentation.SNACKBAR

    def __init__(
        self,
        code: str,
        details: dict[str, Any] | None = None,
        *,
        log_context: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.details = details or {}
        self.log_context = log_context or {}
        Exception.__init__(self, code)


class UnauthorizedError(ApplicationError):
    """The request carries no usable access token."""

    def __init__(self) -> None:
        super().__init__("INVALID_TOKEN")


class ForbiddenError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("FORBIDDEN")


class DependencyUnavailableError(ApplicationError):
    def __init__(self, dependency: str) -> None:
        self.dependency = dependency
        super().__init__("DEPENDENCY_UNAVAILABLE", log_context={"dependency": dependency})


class InvalidDependencyStateError(ApplicationError):
    """A dependency answered with data that cannot be trusted.

    Kept as its own class for diagnostics; clients see `DEPENDENCY_UNAVAILABLE`.
    """

    def __init__(self, dependency: str) -> None:
        self.dependency = dependency
        super().__init__(
            "DEPENDENCY_UNAVAILABLE",
            log_context={"dependency": dependency, "reason": "invalid_state"},
        )
