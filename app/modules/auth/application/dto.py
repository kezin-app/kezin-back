from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from app.common.authorization.restriction import SessionScope
from app.common.contracts.people import PersonRefValue
from app.common.pagination.schemas import PaginationMeta
from app.modules.auth.domain.entities import AuthSession

SignOutScope = Literal["this_device", "all_devices"]


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


@dataclass(frozen=True, slots=True)
class SessionTokensDto:
    """`AuthTokens` of auth.yaml; the refresh token appears only in sign-in and refresh."""

    access_token: str
    refresh_token: str
    access_expires_at: datetime
    refresh_expires_at: datetime


@dataclass(frozen=True, slots=True)
class AccountRestrictionDto:
    """What the full-screen restricted state shows (`AuthAccountRestriction`, BRQ-01 A19).

    `status_reason_code` is the users module's reason key; the API localizes it.
    """

    status: Literal["suspended", "banned"]
    blocked_until: datetime | None
    status_reason_code: str | None
    appeal_case_id: UUID | None


@dataclass(frozen=True, slots=True)
class RefreshResultDto:
    tokens: SessionTokensDto
    consent_required: bool
    session_scope: SessionScope
    account_restriction: AccountRestrictionDto | None


@dataclass(frozen=True, slots=True)
class SessionItemDto:
    """One active session in the sessions list; no install or device identifier."""

    session_id: UUID
    platform: str
    device_label: str | None
    app_version: str | None
    created_at: datetime
    last_active_at: datetime
    is_current: bool

    @classmethod
    def from_entity(cls, session: AuthSession, *, current_session_id: UUID) -> SessionItemDto:
        return cls(
            session_id=session.id,
            platform=session.platform,
            device_label=session.device_label,
            app_version=session.app_version,
            created_at=session.created_at,
            last_active_at=session.last_active_at,
            is_current=session.id == current_session_id,
        )


@dataclass(slots=True)
class SessionsPageDto:
    items: list[SessionItemDto]
    pagination: PaginationMeta


__all__ = [
    "AccountRestrictionDto",
    "RefreshResultDto",
    "SessionItemDto",
    "SessionTokensDto",
    "SessionsPageDto",
    "SignOutScope",
]


@dataclass(frozen=True, slots=True)
class SmsCodeRequestedDto:
    """`AuthSmsCodeResponse` of auth.yaml (BRQ-01 R7)."""

    otp_request_id: UUID
    code_length: int
    expires_at: datetime
    resend_available_at: datetime


@dataclass(frozen=True, slots=True)
class SignedInDto:
    """`AuthSignedIn` of auth.yaml: a known identity signed in (BRQ-01 S3.4, A19, A22)."""

    user_id: UUID
    tokens: SessionTokensDto
    consent_required: bool
    session_scope: SessionScope
    account_restriction: AccountRestrictionDto | None


@dataclass(frozen=True, slots=True)
class RegistrationRequiredDto:
    """`AuthRegistrationRequired` of auth.yaml: a verified identity without an account (S5)."""

    registration_token: str
    registration_expires_at: datetime
    identity_kind: Literal["phone", "apple", "google"]


SignInResultDto = SignedInDto | RegistrationRequiredDto


@dataclass(frozen=True, slots=True)
class PhoneVerifiedDto:
    """`AuthPhoneVerified` of auth.yaml: the phone is attached to the caller (BRQ-01 S4.3)."""

    phone_verified_at: datetime


@dataclass(frozen=True, slots=True)
class PhoneLinkRequiredDto:
    """`AuthPhoneLinkRequired` of auth.yaml: the phone belongs to account A (BRQ-01 A12).

    `existing_account` is A's person reference only: never its phone or e-mail.
    """

    link_token: str
    link_expires_at: datetime
    existing_account: PersonRefValue


PhoneVerificationResultDto = PhoneVerifiedDto | PhoneLinkRequiredDto


@dataclass(frozen=True, slots=True)
class UserDeletionDto:
    """What auth reads from `users.user.deleted` v2 (`_events.md`; BRQ-02 S5.3, A9).

    `kept_object_ids` are the ids that a held scope of module `auth` names: they stay until
    their hold is released.
    """

    user_id: UUID
    kept_object_ids: frozenset[UUID]


@dataclass(frozen=True, slots=True)
class RemovedUserAccessDto:
    identities: int
    sessions: int
    staff_credentials: int


@dataclass(frozen=True, slots=True)
class StaffIdentityDto:
    """`AuthStaffIdentity` of auth.yaml: who signed in, never the credentials."""

    user_id: UUID
    email: str
    display_name: str
    role: str
    is_emergency: bool


@dataclass(frozen=True, slots=True)
class StaffSignedInDto:
    """A staff sign-in. `refresh_token` travels only in the httpOnly cookie (Decision D-8), never
    in the response body."""

    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    access_expires_at: datetime
    idle_expires_at: datetime
    staff: StaffIdentityDto


@dataclass(frozen=True, slots=True)
class StaffMeDto:
    """`AuthStaffMeResponse` of auth.yaml: the signed-in staff member and the idle expiry."""

    staff: StaffIdentityDto
    idle_expires_at: datetime
