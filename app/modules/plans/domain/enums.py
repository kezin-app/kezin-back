from enum import StrEnum


class PlanItemRole(StrEnum):
    """Whose side of the event the item is (BRQ-08 S1 steps 1-2, R2)."""

    PARTICIPANT = "participant"
    ORGANIZER = "organizer"


class PlanItemRelation(StrEnum):
    """The stored relation of an item (`plans.md` §2); live statuses are read through ports."""

    GOING = "going"
    WAITLISTED = "waitlisted"
    PENDING = "pending"
    ORGANIZING = "organizing"


class ReminderKind(StrEnum):
    """r24 fires 24 h before the start, r2 two hours before (BRQ-08 R3)."""

    R24 = "r24"
    R2 = "r2"


class ReminderStatus(StrEnum):
    """`plan_reminders` state machine (`plans.md` §3; BRQ-08 4.6)."""

    SCHEDULED = "scheduled"
    SENT = "sent"
    CANCELLED = "cancelled"
