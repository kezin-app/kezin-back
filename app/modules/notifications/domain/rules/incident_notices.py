"""Incident notice rules (BRQ-13 S5 step 3, AC11; `notifications.md` §2, §10
Q-NOTIFICATIONS-2; SPEC N-2, N-4).

The notice is the `incident_notice` type: it cannot be switched off and is never held. Staff
write its text per language; a recipient gets their language, else `ru`, else any written text.
Delivery runs in batches of 500 recipients.
"""

from collections.abc import Collection, Mapping
from typing import Final, Literal
from uuid import UUID

DELIVER_INCIDENT_NOTICE_BATCH_JOB_NAME: Final = "notifications.deliver_incident_notice_batch"
BATCH_SIZE: Final = 500
FALLBACK_LANGUAGE: Final = "ru"

type IncidentChannel = Literal["in_app", "push", "sms"]
CHANNELS: Final[tuple[IncidentChannel, ...]] = ("in_app", "push", "sms")


def notice_channels(channels: Collection[str]) -> tuple[IncidentChannel, ...]:
    """The known channels in a stable order; an unknown value is left out."""
    return tuple(channel for channel in CHANNELS if channel in channels)


def creates_items(channels: Collection[str]) -> bool:
    """A center item exists when the notice goes in-app or by push (the push opens it)."""
    return "in_app" in channels or "push" in channels


def needs_delivery(channels: Collection[str]) -> bool:
    return "push" in channels or "sms" in channels


def notice_text(texts: Mapping[str, str], language: str | None) -> str | None:
    """The text in `language`, else `ru`, else the first written one."""
    for candidate in (language, FALLBACK_LANGUAGE):
        if candidate and texts.get(candidate):
            return texts[candidate]
    return next((text for text in texts.values() if text), None)


def batch_queueing_lock(notice_id: UUID, batch: int) -> str:
    return f"{DELIVER_INCIDENT_NOTICE_BATCH_JOB_NAME}:{notice_id}:{batch}"
