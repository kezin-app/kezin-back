import logging
from datetime import datetime

from app.common.exceptions.base import ApplicationError
from app.common.idempotency.entities import StoredResponse


class IdempotencyKeyReusedError(ApplicationError):
    """The key was already used by the same principal and operation with another request."""

    def __init__(self, scope: str) -> None:
        super().__init__("IDEMPOTENCY_KEY_REUSED", log_context={"scope": scope})


class IdempotencyKeyInProgressError(ApplicationError):
    """The first request with this key has not finished yet."""

    log_level = logging.INFO

    def __init__(self, scope: str, retry_at: datetime) -> None:
        self.retry_at = retry_at
        super().__init__(
            "IDEMPOTENCY_KEY_IN_PROGRESS",
            {"retry_at": retry_at},
            log_context={"scope": scope},
        )


class IdempotentReplay(Exception):
    """Ends a repeated request with the stored first response; the route is not run."""

    def __init__(self, scope: str, response: StoredResponse) -> None:
        self.scope = scope
        self.response = response
        super().__init__(scope)
