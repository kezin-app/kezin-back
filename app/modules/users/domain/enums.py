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
    "FeedMode",
    "Gender",
    "HoldReleaseCause",
    "IdentityFlagReason",
    "InterfaceLanguage",
    "SpokenLanguage",
    "StatusChangeCause",
    "UserLanguage",
    "UserRole",
    "UserStatus",
    "UserTheme",
]


class UserLanguage(StrEnum):
    EN = "en"
    RU = "ru"
    KK = "kk"


class UserTheme(StrEnum):
    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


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
