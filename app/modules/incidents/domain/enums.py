from enum import StrEnum


class IncidentStatus(StrEnum):
    """Lifecycle of an incident (`incidents.md` §3; BRQ-13 4.6). The members are in forward
    order: the status never moves back."""

    OPEN = "open"
    CONTAINED = "contained"
    AUTHORITY_NOTIFIED = "authority_notified"
    USERS_NOTIFIED = "users_notified"
    REMEDIATED = "remediated"
    CLOSED = "closed"


class IncidentClassification(StrEnum):
    """Assessment of an incident (BRQ-13 A14). Set by an `assess` step; never back to
    `undetermined` once assessed."""

    UNDETERMINED = "undetermined"
    PERSONAL_DATA_BREACH = "personal_data_breach"
    NOT_PERSONAL_DATA_BREACH = "not_personal_data_breach"


class IncidentStepKind(StrEnum):
    """Checklist step kinds (BRQ-13 S5 step 2). `notify_users` is recorded by the user notice;
    a correction is a `note`."""

    CONTAIN = "contain"
    ASSESS = "assess"
    NOTIFY_AUTHORITY = "notify_authority"
    NOTIFY_USERS = "notify_users"
    REMEDIATE = "remediate"
    DOCUMENT = "document"
    NOTE = "note"


class NoticeAudience(StrEnum):
    """Who receives a user notice (BRQ-13 S5 step 3)."""

    LISTED_USERS = "listed_users"
    ALL_ACTIVE_USERS = "all_active_users"


class NoticeChannel(StrEnum):
    """Delivery channels of a user notice (BRQ-13 AC11); SMS is allowed for this notice type
    only (Q-INCIDENTS-2)."""

    IN_APP = "in_app"
    PUSH = "push"
    SMS = "sms"
