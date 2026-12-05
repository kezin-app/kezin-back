"""Reminder scheduling rules (story 18-5; `plans.md` §2, §3, §7; BRQ-08 R3, A5, A6, AC7;
plans-design.md "Reminders").

`fire_at` is always the event start read from `EventReader` minus the kind's offset, never a
payload copy. A reminder is scheduled only while its `fire_at` is in the future (A5). Pure: the
caller passes `now`, read once per use case. Story 18-6 adds the fire-time match at the end.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from app.modules.plans.domain.entities import PlanReminder
from app.modules.plans.domain.enums import ReminderKind, ReminderStatus

REMINDER_OFFSETS: Final[Mapping[ReminderKind, timedelta]] = {
    ReminderKind.R24: timedelta(hours=24),
    ReminderKind.R2: timedelta(hours=2),
}


def fire_at_for(kind: ReminderKind, start_at: datetime) -> datetime:
    """When a reminder of `kind` fires for an event starting at `start_at` (BRQ-08 R3)."""
    return start_at - REMINDER_OFFSETS[kind]


def is_schedulable(fire_at: datetime, now: datetime) -> bool:
    """A reminder is created or moved only to a time still ahead (BRQ-08 A5)."""
    return fire_at > now


class ReminderChange(StrEnum):
    """What one kind of a user's reminders needs so it fires at the current start."""

    CREATE = "create"  # no scheduled row, never sent, the time is ahead
    RESCHEDULE = "reschedule"  # the scheduled row fires at another time, the new one is ahead
    CANCEL = "cancel"  # the scheduled row's new time has passed (D-PLN-42)
    KEEP = "keep"  # the scheduled row already fires at the current time
    NONE = "none"  # nothing to schedule: already sent, or the time has passed


@dataclass(frozen=True)
class ReminderPlan:
    kind: ReminderKind
    change: ReminderChange
    fire_at: datetime
    reminder: PlanReminder | None  # the scheduled row the change applies to


def plan_reminders(
    rows: Sequence[PlanReminder], start_at: datetime, now: datetime
) -> tuple[ReminderPlan, ...]:
    """One plan per kind, from every stored row of one user and event (any status).

    A kind that was already sent is not scheduled again (D-PLN-41): a time change after a
    reminder went out does not repeat it. Cancelled rows are history and do not block a new one
    (a user who left and joined again gets reminders again).
    """
    plans = []
    for kind in ReminderKind:
        fire_at = fire_at_for(kind, start_at)
        of_kind = [row for row in rows if row.kind is kind]
        scheduled = next((row for row in of_kind if row.status is ReminderStatus.SCHEDULED), None)
        if scheduled is not None:
            if not is_schedulable(fire_at, now):
                change = ReminderChange.CANCEL
            elif scheduled.fire_at != fire_at:
                change = ReminderChange.RESCHEDULE
            else:
                change = ReminderChange.KEEP
        elif is_schedulable(fire_at, now) and not any(
            row.status is ReminderStatus.SENT for row in of_kind
        ):
            change = ReminderChange.CREATE
        else:
            change = ReminderChange.NONE
        plans.append(ReminderPlan(kind=kind, change=change, fire_at=fire_at, reminder=scheduled))
    return tuple(plans)


# Story 18-6: the fire-time re-check (`plans.md` §7; AD-16) and the sweep window (D-18).

SWEEP_MAX_LATENESS: Final = timedelta(minutes=15)

# The event states in which a reminder may fire; a frozen event (hidden, under review, draft)
# keeps its reminders scheduled for a resume (`_lifecycle.md` T5, T6).
_FIRING_STATE: Final = "published"


class FireCheck(StrEnum):
    """The outcome of the fire-time re-check of one reminder; anything but `due` is a no-op."""

    DUE = "due"
    NOT_SCHEDULED = "not_scheduled"  # gone, sent or cancelled
    MOVED = "moved"  # the row fires at another time than the run (a newer run exists)
    NO_EVENT = "no_event"  # unknown to `EventReader`
    NOT_PUBLISHED = "not_published"  # frozen, cancelled or completed
    START_CHANGED = "start_changed"  # start minus the offset no longer equals the time
    NOT_GOING = "not_going"  # the user left, was removed or is not going


def check_event_fire(
    kind: ReminderKind, fire_at: datetime, *, state: str, start_at: datetime
) -> FireCheck:
    """The event half of the re-check: the event is published and its current start minus the
    kind's offset is exactly the reminder's time (BRQ-08 A6, AC7)."""
    if state != _FIRING_STATE:
        return FireCheck.NOT_PUBLISHED
    if fire_at_for(kind, start_at) != fire_at:
        return FireCheck.START_CHANGED
    return FireCheck.DUE
