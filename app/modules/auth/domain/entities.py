from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(slots=True)
class DeviceInfo:
    """Device fields of the template login request (removed in story 9)."""

    device_id: str
    os: str
    os_version: str
    model: str
    app_version: str
    push_provider: str | None = None
    push_token: str | None = None


@dataclass(slots=True)
class DeviceNotifications:
    push_provider: str | None = None
    push_token: str | None = None


@dataclass(slots=True)
class LoginRequest:
    """A pending template e-mail OTP login with the device that will hold the session."""

    id: str
    user_id: UUID
    client_device_id: str
    platform: str
    device_label: str | None
    app_version: str | None
    otp_hash: str
    attempts_left: int
    expires_at: datetime
    consumed_at: datetime | None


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
