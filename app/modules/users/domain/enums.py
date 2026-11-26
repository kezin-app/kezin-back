from enum import StrEnum

from app.common.authorization.enums import UserRole as UserRole
from app.common.authorization.enums import UserStatus as UserStatus

__all__ = [
    "AccountHoldKind",
    "AccountHoldSource",
    "HoldReleaseCause",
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
