import logging
from datetime import datetime

from app.common.exceptions.base import ApplicationError


class RateLimitedError(ApplicationError):
    """A rolling-window request limit is reached; the client may retry at `retry_at`."""

    log_level = logging.INFO

    def __init__(self, *, retry_at: datetime, counter: str) -> None:
        super().__init__(
            "RATE_LIMITED",
            {"retry_at": retry_at},
            log_context={"counter": counter},
        )
