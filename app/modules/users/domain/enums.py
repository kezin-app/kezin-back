from enum import StrEnum

from app.common.authorization.enums import UserRole as UserRole
from app.common.authorization.enums import UserStatus as UserStatus

__all__ = [
    "AccountHoldKind",
    "AcknowledgmentType",
    "AccountHoldSource",
    "AgeReviewStatus",
    "CommercialSetBy",
    "ConsentMethod",
    "ConsentType",
    "DataExportSource",
    "DataSubjectRequestKind",
    "DataSubjectRequestStatus",
    "ReceivedVia",
    "DataExportStatus",
    "DeletionEventReason",
    "DeletionReason",
    "DeletionSource",
    "DeletionStatus",
    "FeedMode",
    "Gender",
    "ProfilePhoto",
    "HoldReleaseCause",
    "IdentityFlagReason",
    "InterfaceLanguage",
    "Language",
    "SpokenLanguage",
    "StatusChangeCause",
    "UserRole",
    "UserStatus",
]


class Language(StrEnum):
    EN = "en"
    RU = "ru"
    KK = "kk"


class AccountHoldKind(StrEnum):
    SUSPENSION = "suspension"
    BAN = "ban"
    DELETION = "deletion"
    AGE_CHECK = "age_check"
    MERGE = "merge"


class AccountHoldSource(StrEnum):
    REPORTS_ACTION = "reports_action"
    USER = "user"
    STAFF = "staff"
    C1_WITHDRAWAL = "c1_withdrawal"
    AGE_CHECK = "age_check"
    MERGE = "merge"


class HoldReleaseCause(StrEnum):
    MODERATION_REVERTED = "moderation_reverted"
    MODERATION_ENDED = "moderation_ended"


class StatusChangeCause(StrEnum):
    MODERATION_APPLIED = "moderation_applied"
    MODERATION_REVERTED = "moderation_reverted"
    MODERATION_ENDED = "moderation_ended"
    DELETION_REQUESTED = "deletion_requested"
    AGE_CHECK = "age_check"
    MERGE = "merge"


class InterfaceLanguage(StrEnum):
    SYSTEM = "system"
    RU = "ru"
    KK = "kk"
    EN = "en"


class FeedMode(StrEnum):
    PERSONALIZED = "personalized"
    NON_PERSONALIZED = "non_personalized"


class AcknowledgmentType(StrEnum):
    PARTICIPANT = "participant"
    ORGANIZER = "organizer"


class ConsentType(StrEnum):
    C1 = "c1"
    C2 = "c2"
    C5 = "c5"


class ConsentMethod(StrEnum):
    REGISTRATION = "registration"
    SETTINGS = "settings"
    PUSH_LINK = "push_link"
    RE_CONSENT = "re_consent"
    TEXT_CHANGED = "text_changed"
    DELETION = "deletion"


class IdentityFlagReason(StrEnum):
    UNDER_AGE_REGISTRATION = "under_age_registration"
    SUSPECTED_MINOR = "suspected_minor"


class AgeReviewStatus(StrEnum):
    OPEN = "open"
    REFUSED = "refused"
    ALLOWED = "allowed"


class Gender(StrEnum):
    """Private and self-declared (users.md §2.1; Decision Q-GENDER)."""

    FEMALE = "female"
    MALE = "male"


class SpokenLanguage(StrEnum):
    RU = "ru"
    KK = "kk"
    EN = "en"
    OTHER = "other"


class CommercialSetBy(StrEnum):
    USER = "user"
    MODERATOR = "moderator"


class DeletionSource(StrEnum):
    """Who started the deletion (users.md §2.6 `source`)."""

    USER = "user"
    STAFF = "staff"


class DeletionReason(StrEnum):
    """users.md §2.6 `reason`."""

    USER_REQUEST = "user_request"
    CONSENT_WITHDRAWN = "consent_withdrawn"
    DATA_SUBJECT_REQUEST = "data_subject_request"
    UNDER_AGE = "under_age"


class DeletionStatus(StrEnum):
    """The deletion request's state (users.md §2.6, §3)."""

    REQUESTED = "requested"
    SIGN_IN_BLOCKED = "sign_in_blocked"
    COMPLETED = "completed"
    PARTIALLY_HELD = "partially_held"


class DeletionEventReason(StrEnum):
    """`reason` of `users.user.deletion_requested` v1 (`_events.md`)."""

    USER = "user"
    STAFF = "staff"
    UNDER_AGE = "under_age"


class DataExportSource(StrEnum):
    """Who asked for the export (users.md §2.8 `source`)."""

    USER = "user"
    STAFF = "staff"


class DataExportStatus(StrEnum):
    """The export's state (users.md §2.8, §3; BRQ-02 4.6)."""

    PREPARING = "preparing"
    READY = "ready"
    EXPIRED = "expired"


class ProfilePhoto(StrEnum):
    """The two profile photos; the value is the media purpose (BRQ-02 S9)."""

    AVATAR = "avatar"
    COVER = "cover"


class DataSubjectRequestKind(StrEnum):
    """What the person asked for (users.md §2.9 `kind`)."""

    EXPORT = "export"
    DELETION = "deletion"


class DataSubjectRequestStatus(StrEnum):
    """users.md §2.9 `status`; BRQ-13 A12: executed only after verification."""

    AWAITING_VERIFICATION = "awaiting_verification"
    VERIFIED = "verified"
    EXECUTED = "executed"
    REJECTED = "rejected"


class ReceivedVia(StrEnum):
    """How the request reached staff (`received_via`; the API contract's four values)."""

    EMAIL = "email"
    LETTER = "letter"
    PHONE_CALL = "phone_call"
    OTHER = "other"
