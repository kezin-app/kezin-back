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


# Story 18-4: the My events list (`modules/plans.yaml`).


class PlanSection(StrEnum):
    """One section per call (Q-PLANS-1; BRQ-08 S1 steps 1-2)."""

    UPCOMING = "upcoming"
    PAST = "past"


class PlanParticipationStatus(StrEnum):
    """Status of a participant item; `missed` is only ever shown to the caller (BRQ-08 R1)."""

    GOING = "going"
    WAITLISTED = "waitlisted"
    PENDING = "pending"
    ATTENDED = "attended"
    MISSED = "missed"
    UNRECORDED = "unrecorded"


class PlanOrganizerCheckOff(StrEnum):
    """Status of an organizer item in past (BRQ-08 R2, BRQ-06 R6)."""

    CHECK_OFF_OPEN = "check_off_open"
    RECORDED = "recorded"
    NOT_RECORDED = "not_recorded"


class PlanNextAction(StrEnum):
    """The next action shown on an item (BRQ-08 S1 step 1; D-18)."""

    NONE = "none"
    CONFIRM_ATTENDANCE = "confirm_attendance"
    SHOW_QR = "show_qr"
    SCAN_QR = "scan_qr"
    CHECK_OFF = "check_off"
