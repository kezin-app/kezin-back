from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(slots=True)
class AuthSession:
    """A row of `auth_sessions` (auth.md §2.2); `id` is the access token claim `sid`."""

    id: UUID
    user_id: UUID
    kind: str
    platform: str
    scope: str
    device_label: str | None
    app_version: str | None
    refresh_token_hash: str
    previous_refresh_token_hash: str | None
    created_at: datetime
    last_active_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    revoke_reason: str | None = None
    revoked_by_session_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class AuthIdentity:
    """A row of `auth_identities` (auth.md §2.1) as the link of BRQ-01 A12 reads it."""

    user_id: UUID
    provider: str
    subject: str


@dataclass(frozen=True, slots=True)
class StaffCredentials:
    """A row of `auth_staff_credentials` (auth.md §2.3). The password hash and the setup token
    hash are read only to be checked or replaced and are never logged."""

    user_id: UUID
    email: str
    password_hash: str | None
    password_set_at: datetime | None
    setup_token_hash: str | None
    setup_token_expires_at: datetime | None
    failed_attempts: int
    locked_until: datetime | None
    is_emergency: bool
    disabled_at: datetime | None
    last_sign_in_at: datetime | None
    created_at: datetime
