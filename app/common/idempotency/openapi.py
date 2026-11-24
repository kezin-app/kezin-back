from typing import Any

from app.common.responses.error_response import ErrorResponse

IDEMPOTENCY_RESPONSES: dict[int | str, dict[str, Any]] = {
    409: {
        "model": ErrorResponse,
        "description": (
            "`IDEMPOTENCY_KEY_REUSED`: the key was already used with another request. "
            "`IDEMPOTENCY_KEY_IN_PROGRESS`: the first request with this key is still running; "
            "`details.retry_at` says when to retry."
        ),
    },
}
