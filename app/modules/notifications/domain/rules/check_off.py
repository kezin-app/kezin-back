"""The N15 check-off reminder at fire time (BRQ-10 S4, R9, A7, A11, AC13; `_lifecycle.md` "Fire-time
checks of scheduled jobs"; `notifications.md` §7).

The schedule is armed from the event's end by the event reactions (story 20-8). At `fire_at` the
job re-reads the event and decides here whether the reminder still applies.
"""

from datetime import datetime
from enum import StrEnum
from typing import Final
from uuid import UUID, uuid5

FIRE_CHECK_OFF_REMINDERS_JOB_NAME: Final = "notifications.fire_check_off_reminders"
FIRE_CHECK_OFF_REMINDERS_CRON: Final = "* * * * *"
# Schedules handled in one run; the job runs every minute, so a backlog drains.
FIRE_BATCH_LIMIT: Final = 200

PUBLISHED_STATE: Final = "published"
# Stable namespace of the N15 source ids (`notifications.source_outbox_id`).
_SOURCE_NAMESPACE: Final = UUID("6f1c4a52-7a1d-4b3e-9c55-0d2b8f6e1a11")


class FireVerdict(StrEnum):
    """What the fire-time job does with one due schedule before it looks at the participants."""

    SKIP = "skip"
    REARM = "rearm"
    CHECK = "check"


def check_off_source_id(event_id: UUID) -> UUID:
    """N15 goes once per event (R9): one source id per event makes a repeated run create no
    second row for the organizer."""
    return uuid5(_SOURCE_NAMESPACE, f"check_off:{event_id}")


def judge_schedule(state: str | None, *, fire_at: datetime, end_at: datetime | None) -> FireVerdict:
    """The event must be `published` (an unpublished, hidden, cancelled, completed or missing
    event is skipped, A11) and its end must be the scheduled time. An end moved later re-arms the
    schedule at the new end; an end moved earlier belongs to a re-armed schedule that is not this
    one, so it is skipped."""
    if state != PUBLISHED_STATE or end_at is None:
        return FireVerdict.SKIP
    if end_at == fire_at:
        return FireVerdict.CHECK
    return FireVerdict.REARM if end_at > fire_at else FireVerdict.SKIP
