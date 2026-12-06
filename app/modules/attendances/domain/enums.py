from enum import StrEnum


class AttendanceMethod(StrEnum):
    """Stored spelling (`checkoff`); the API and the event payload spell it `check_off` (D-ATT-3)."""

    QR = "qr"
    CHECKOFF = "checkoff"
    MODERATOR = "moderator"
    AUTHOR = "author"


class CorrectionActorKind(StrEnum):
    PARTICIPANT = "participant"
    ORGANIZER = "organizer"
    MODERATOR = "moderator"
    SYSTEM = "system"


class ActorKind(StrEnum):
    """Who removed a record, as `attendances.record.removed` spells it (`_events.md`)."""

    ORGANIZER = "organizer"
    STAFF = "staff"


class CorrectionAction(StrEnum):
    ADD = "add"
    REMOVE = "remove"


class StaffReadOnlyReason(StrEnum):
    """Why the staff Attendance tab is read-only (attendances.admin.yaml `read_only_reason`)."""

    INSIDE_WINDOW = "inside_window"
    ROLE_READ_ONLY = "role_read_only"
