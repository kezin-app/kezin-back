"""The N4 merge of params within 10 minutes (BRQ-10 A3; `notifications.md` §2 "N4 merge").

`old` keeps the values from the first change, `new` takes the latest values. A field first changed
by a later event takes its `old` value from that event, so the merged text still shows where the
field came from.
"""

from datetime import timedelta
from typing import Final

from app.modules.notifications.domain.rules.params import (
    EVENT_TITLE,
    NEW,
    OLD,
    NotificationParams,
    ParamValue,
)

MERGE_WINDOW: Final = timedelta(minutes=10)


def merge_key(event_id: object) -> str:
    return f"n4:{event_id}"


def merge_event_change_params(
    existing: NotificationParams, incoming: NotificationParams
) -> NotificationParams:
    existing_old = _values(existing.get(OLD))
    incoming_old = _values(incoming.get(OLD))
    merged_old = {**incoming_old, **existing_old}
    merged_new = {**_values(existing.get(NEW)), **_values(incoming.get(NEW))}
    merged: NotificationParams = {OLD: merged_old, NEW: merged_new}
    title = incoming.get(EVENT_TITLE, existing.get(EVENT_TITLE))
    if title is not None:
        merged[EVENT_TITLE] = title
    return merged


def _values(value: ParamValue | None) -> dict[str, str]:
    return dict(value) if isinstance(value, dict) else {}
