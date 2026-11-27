from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    HoldReleaseCause,
    StatusChangeCause,
    UserLanguage,
    UserRole,
    UserStatus,
    UserTheme,
)


@dataclass(slots=True)
class User:
    id: UUID
    email: str
    role: UserRole
    status: UserStatus
    is_verified: bool
    created_at: datetime
    is_user_data_uploaded: bool = False
    authorization_version: int = 1


@dataclass(slots=True)
class PhoneNumber:
    country_code: str | None
    dial_code: str
    number: str


@dataclass(slots=True)
class UserProfile:
    user_id: UUID
    full_name: str
    phone_number: PhoneNumber | None
    avatar_url: str | None
    avatar_object_key: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


@dataclass(slots=True)
class UserPreferences:
    user_id: UUID
    language: UserLanguage
    theme: UserTheme
    push_notifications_enabled: bool
    email_notifications_enabled: bool
    marketing_notifications_enabled: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class NewAccountHold:
    """A hold to insert (users.md §2.1a); `source_ref` makes a redelivered writer a no-op."""

    kind: AccountHoldKind
    source: AccountHoldSource
    source_ref: UUID | None
    starts_at: datetime
    ends_at: datetime | None = None
    reason_code: str | None = None
    case_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class AccountHold:
    hold_id: UUID
    user_id: UUID
    kind: AccountHoldKind
    source: AccountHoldSource
    source_ref: UUID | None
    reason_code: str | None
    case_id: UUID | None
    starts_at: datetime
    ends_at: datetime | None
    created_at: datetime
    released_at: datetime | None
    release_cause: HoldReleaseCause | None


@dataclass(frozen=True, slots=True)
class HoldRelease:
    """Release the active hold of the user whose `source_ref` matches (users.md §2.1a)."""

    source_ref: UUID
    release_cause: HoldReleaseCause


@dataclass(frozen=True, slots=True)
class DerivedAccountStatus:
    """The derived columns of `users`: the status and the fields of the deciding hold."""

    status: UserStatus
    status_until: datetime | None
    status_reason_code: str | None
    status_case_id: UUID | None


@dataclass(frozen=True, slots=True)
class LockedAccount:
    """A users row read under `FOR UPDATE` for a status recompute."""

    user_id: UUID
    role: UserRole
    derived: DerivedAccountStatus
    authorization_version: int
    deleted_at: datetime | None


@dataclass(frozen=True, slots=True)
class AccountStatusChange:
    user_id: UUID
    previous_status: UserStatus
    derived: DerivedAccountStatus
    cause: StatusChangeCause
    authorization_version: int
    at: datetime
