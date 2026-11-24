import json

from fastapi import Response

from app.common.idempotency.entities import StoredResponse


def stored_http_response(stored: StoredResponse) -> Response:
    """Render a stored response; keys are sorted so the first response and a replay match."""
    if stored.body is None:
        return Response(status_code=stored.status_code)
    content = json.dumps(
        stored.body,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return Response(
        status_code=stored.status_code,
        content=content.encode("utf-8"),
        media_type="application/json",
    )
