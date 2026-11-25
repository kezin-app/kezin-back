import math
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from app.common.json_text import unstorable_text_reason


class InvalidPayloadError(ValueError):
    """A payload or job args value that cannot be stored as JSON."""


def to_json_safe(value: Any, path: str) -> Any:
    """Return `value` as plain JSON data.

    Ids and times are converted: UUID to its string, an aware datetime to ISO 8601 in UTC, a
    date to ISO 8601. Anything JSON cannot hold is refused, naming where it sits.
    """
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        _assert_storable_text(value, path)
        return str(value)
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise InvalidPayloadError(f"{path} is not a finite number")
        return value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            raise InvalidPayloadError(f"{path} is a datetime without a time zone")
        return value.astimezone(UTC).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        converted: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise InvalidPayloadError(f"{path} has the non-text key {key!r}")
            _assert_storable_text(key, f"{path} key {key!r}")
            converted[key] = to_json_safe(item, f"{path}.{key}")
        return converted
    if isinstance(value, (list, tuple)):
        return [to_json_safe(item, f"{path}[{index}]") for index, item in enumerate(value)]
    raise InvalidPayloadError(f"{path} has the type {type(value).__name__}, which JSON cannot hold")


def _assert_storable_text(text: str, path: str) -> None:
    reason = unstorable_text_reason(text)
    if reason is not None:
        raise InvalidPayloadError(f"{path} holds {reason}")
