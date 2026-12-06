"""Which event and join events become which notification, and with which values (story 20-8;
`notifications.md` §2 "Delivery rules", §6.2; BRQ-10 R1, A3; BRQ-04 R8, S3.2, S5.5; BRQ-05 AC11,
A7; BRQ-13 A6). Pure functions over payload values; the subscribers read the payload and the use
cases write the rows."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Final
from uuid import UUID

from app.modules.notifications.domain.rules.params import (
    END_AT,
    MEETING_POINT,
    PLACE_NAME,
    START_AT,
)

PRIVATE_EVENT_TYPE: Final = "private"

# `events.event.published`: N8 only for a publication that went through review (BRQ-04 S4).
REVIEWED_PUBLISH_VIAS: Final = frozenset({"review_approved", "auto_approved"})
# `events.event.hidden`: a stop-word match is the system's own automatic hide, handled by
# reports; only a moderator hide or a removal tells the participants.
NOTIFIED_HIDE_KINDS: Final = frozenset({"moderator", "removed"})
# `events.event.unpublished`: an event in review has no participants to tell.
NOTIFIED_UNPUBLISH_STATE: Final = "published"
# `participations.participation.ended` and `participations.waitlist.closed`.
RELEASED_END_REASON: Final = "released"
EVENT_STARTED_CLOSE_REASON: Final = "event_started"

# `changed_fields` names of the events module -> (payload key of `old`/`new`, param key).
_CHANGE_FIELDS: Final = (
    ("start_at", "start_at", START_AT),
    ("end_at", "end_at", END_AT),
    ("location", "location_text", PLACE_NAME),
    ("meeting_point", "meeting_point_text", MEETING_POINT),
)

type ChangeValues = dict[str, str]


def is_private_event(event_type: object) -> bool:
    return event_type == PRIVATE_EVENT_TYPE


def snapshot_audience(*groups: Iterable[UUID]) -> list[UUID]:
    """The users of the payload snapshots (`joined_user_ids`, `waitlisted_user_ids`) without
    repeats, in payload order. Never read again later (AD-4)."""
    return list(dict.fromkeys(user_id for group in groups for user_id in group))


def change_values(
    changed_fields: Sequence[str], old: Mapping[str, object], new: Mapping[str, object]
) -> tuple[ChangeValues, ChangeValues]:
    """The `old` and `new` params of an N4: only the schedule and place fields that changed. A
    value that became empty is the empty text, so the text can show it as missing."""
    old_values: ChangeValues = {}
    new_values: ChangeValues = {}
    for field, payload_key, param_key in _CHANGE_FIELDS:
        if field not in changed_fields:
            continue
        old_values[param_key] = _text(old.get(payload_key))
        new_values[param_key] = _text(new.get(payload_key))
    return old_values, new_values


def _text(value: object) -> str:
    return "" if value is None else str(value)
