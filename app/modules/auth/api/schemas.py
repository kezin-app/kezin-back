from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.common.authorization.exceptions import localized_status_reason
from app.common.contracts.sessions import SessionDevice
from app.common.pagination.schemas import PaginationMeta
from app.common.responses.person_ref import PersonRef
from app.modules.auth.application.dto import (
    AccountRestrictionDto,
    PhoneLinkRequiredDto,
    PhoneVerificationResultDto,
    PhoneVerifiedDto,
    RefreshResultDto,
    RegistrationRequiredDto,
    SessionItemDto,
    SessionsPageDto,
    SessionTokensDto,
    SignedInDto,
    SignInResultDto,
    SignOutScope,
    SmsCodeRequestedDto,
)
from app.modules.auth.domain.entities import DeviceInfo, DeviceNotifications
from app.modules.auth.domain.rules.otp import E164_PATTERN


class DeviceInfoRequest(BaseModel):
    device_id: str = Field(..., min_length=1, max_length=255)
    os: str = Field(..., max_length=64)
    os_version: str = Field(..., max_length=64)
    model: str = Field(..., max_length=128)
    app_version: str = Field(..., max_length=64)
    push_provider: str | None = Field(None, max_length=32)
    push_token: str | None = Field(None, max_length=4096)

    def to_domain(self) -> DeviceInfo:
        return DeviceInfo(
            device_id=self.device_id,
            os=self.os,
            os_version=self.os_version,
            model=self.model,
            app_version=self.app_version,
            push_provider=self.push_provider,
            push_token=self.push_token,
        )


class LoginRequest(BaseModel):
    email: EmailStr
    device: DeviceInfoRequest


class LoginResponse(BaseModel):
    message: str
    login_request_id: str
    otp_expires_in: int


class VerifyRequest(BaseModel):
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")
    login_request_id: str = Field(..., min_length=1, max_length=64)


class VerifyResponse(BaseModel):
    access_token: str
    refresh_token: str


class DeviceNotificationsRequest(BaseModel):
    push_provider: str | None = Field(None, max_length=32)
    push_token: str | None = Field(None, max_length=4096)

    def to_domain(self) -> DeviceNotifications:
        return DeviceNotifications(push_provider=self.push_provider, push_token=self.push_token)


class DeviceNotificationsResponse(BaseModel):
    pass


# Contract schemas of auth.yaml (`auth_refresh_token`, `auth_sign_out`, `auth_list_sessions`,
# `auth_revoke_session`). Class names match the contract component names.


class ClientPlatform(StrEnum):
    IOS = "ios"
    ANDROID = "android"
    WEB = "web"


class AuthSessionScope(StrEnum):
    FULL = "full"
    ACCOUNT_RESTRICTED = "account_restricted"


class AuthRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., min_length=1, max_length=512)


class AuthTokens(BaseModel):
    model_config = ConfigDict(extra="forbid")

    access_token: str
    refresh_token: str
    token_type: Literal["bearer"]
    access_expires_at: datetime
    refresh_expires_at: datetime

    @classmethod
    def from_dto(cls, dto: SessionTokensDto) -> AuthTokens:
        return cls(
            access_token=dto.access_token,
            refresh_token=dto.refresh_token,
            token_type="bearer",
            access_expires_at=dto.access_expires_at,
            refresh_expires_at=dto.refresh_expires_at,
        )


class AuthAccountRestriction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["suspended", "banned"]
    blocked_until: datetime | None
    status_reason: str
    appeal_case_id: UUID | None

    @classmethod
    def from_dto(cls, dto: AccountRestrictionDto) -> AuthAccountRestriction:
        return cls(
            status=dto.status,
            blocked_until=dto.blocked_until,
            status_reason=localized_status_reason(dto.status_reason_code),
            appeal_case_id=dto.appeal_case_id,
        )


class AuthRefreshResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tokens: AuthTokens
    consent_required: bool
    session_scope: AuthSessionScope
    account_restriction: AuthAccountRestriction | None

    @classmethod
    def from_dto(cls, dto: RefreshResultDto) -> AuthRefreshResponse:
        restriction = dto.account_restriction
        return cls(
            tokens=AuthTokens.from_dto(dto.tokens),
            consent_required=dto.consent_required,
            session_scope=AuthSessionScope(dto.session_scope.value),
            account_restriction=(
                AuthAccountRestriction.from_dto(restriction) if restriction is not None else None
            ),
        )


class AuthSignOutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: SignOutScope


class AuthSessionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    platform: ClientPlatform
    device_label: str | None = Field(..., max_length=128)
    app_version: str | None = Field(..., max_length=32)
    created_at: datetime
    last_active_at: datetime
    is_current: bool

    @classmethod
    def from_dto(cls, dto: SessionItemDto) -> AuthSessionItem:
        return cls(
            session_id=dto.session_id,
            platform=ClientPlatform(dto.platform),
            device_label=dto.device_label,
            app_version=dto.app_version,
            created_at=dto.created_at,
            last_active_at=dto.last_active_at,
            is_current=dto.is_current,
        )


class AuthSessionPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AuthSessionItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: SessionsPageDto) -> AuthSessionPageResponse:
        return cls(
            items=[AuthSessionItem.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class AuthSmsCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The contract pattern is published but checked by the use case, so a number that is not
    # E.164 answers INVALID_PHONE_NUMBER (BRQ-01 A7) instead of VALIDATION_FAILED.
    phone: str = Field(
        ...,
        description="E.164; the client preselects +7 (BRQ-01 S3.1).",
        json_schema_extra={"pattern": E164_PATTERN, "example": "+77011234567"},
    )


class AuthSmsCodeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    otp_request_id: UUID
    code_length: Literal[6]  # the contract's const; `dto.code_length` must match it
    expires_at: datetime
    resend_available_at: datetime

    @classmethod
    def from_dto(cls, dto: SmsCodeRequestedDto) -> AuthSmsCodeResponse:
        return cls(
            otp_request_id=dto.otp_request_id,
            code_length=dto.code_length,  # type: ignore[arg-type]  # validated as Literal[6]
            expires_at=dto.expires_at,
            resend_available_at=dto.resend_available_at,
        )


class AuthIdentityProvider(StrEnum):
    PHONE = "phone"
    APPLE = "apple"
    GOOGLE = "google"


SESSION_APP_VERSION_MAX_LENGTH = 32


class AuthDeviceInfo(BaseModel):
    """Shown in the sessions list only; no install, advertising or hardware identifier (D-10)."""

    model_config = ConfigDict(extra="forbid")

    platform: ClientPlatform
    device_label: str | None = Field(..., max_length=128)

    def to_session_device(self, app_version: str | None) -> SessionDevice:
        """The session's device; `app_version` is the `X-App-Version` header. The contract
        bounds that header by its semver pattern only, so a value longer than the
        `auth_sessions.app_version` column (32) is not stored rather than refused."""
        if app_version is not None and len(app_version) > SESSION_APP_VERSION_MAX_LENGTH:
            app_version = None
        return SessionDevice(
            platform=self.platform.value,
            device_label=self.device_label,
            app_version=app_version,
        )


class AuthSmsCodeVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    otp_request_id: UUID
    code: str = Field(..., pattern=r"^\d{6}$")
    device: AuthDeviceInfo


class AuthAppleSignInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identity_token: str = Field(
        ...,
        min_length=1,
        max_length=8192,
        description="Apple identity token (JWT) from Sign in with Apple.",
    )
    nonce: str = Field(
        ...,
        min_length=16,
        max_length=128,
        description="Raw nonce whose SHA-256 the client put into the Apple request.",
    )
    device: AuthDeviceInfo


class AuthGoogleSignInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id_token: str = Field(..., min_length=1, max_length=8192)
    device: AuthDeviceInfo


class AuthTokensResponse(BaseModel):
    """`AuthTokensResponse` of auth.yaml (`auth_confirm_account_link`); `AuthSignedIn` adds the
    `outcome` to the same fields."""

    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    tokens: AuthTokens
    consent_required: bool
    session_scope: AuthSessionScope
    account_restriction: AuthAccountRestriction | None

    @classmethod
    def from_dto(cls, dto: SignedInDto) -> AuthTokensResponse:
        return cls(**_signed_in_fields(dto))


def _signed_in_fields(dto: SignedInDto) -> dict[str, Any]:
    restriction = dto.account_restriction
    return {
        "user_id": dto.user_id,
        "tokens": AuthTokens.from_dto(dto.tokens),
        "consent_required": dto.consent_required,
        "session_scope": AuthSessionScope(dto.session_scope.value),
        "account_restriction": (
            AuthAccountRestriction.from_dto(restriction) if restriction is not None else None
        ),
    }


class AuthSignedIn(AuthTokensResponse):
    outcome: Literal["signed_in"]

    @classmethod
    def from_dto(cls, dto: SignedInDto) -> AuthSignedIn:
        return cls(outcome="signed_in", **_signed_in_fields(dto))


class AuthRegistrationRequired(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["registration_required"]
    registration_token: str = Field(..., min_length=32, max_length=128)
    registration_expires_at: datetime
    identity_kind: AuthIdentityProvider

    @classmethod
    def from_dto(cls, dto: RegistrationRequiredDto) -> AuthRegistrationRequired:
        return cls(
            outcome="registration_required",
            registration_token=dto.registration_token,
            registration_expires_at=dto.registration_expires_at,
            identity_kind=AuthIdentityProvider(dto.identity_kind),
        )


AuthSignInResponse = Annotated[
    AuthSignedIn | AuthRegistrationRequired, Field(discriminator="outcome")
]


def sign_in_response(dto: SignInResultDto) -> AuthSignedIn | AuthRegistrationRequired:
    if isinstance(dto, SignedInDto):
        return AuthSignedIn.from_dto(dto)
    return AuthRegistrationRequired.from_dto(dto)


# Phone verification and account link (`auth_request_phone_verification_code`,
# `auth_verify_phone`, `auth_confirm_account_link`; BRQ-01 S4.3, A12).


class AuthPhoneVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    otp_request_id: UUID
    code: str = Field(..., pattern=r"^\d{6}$")


class AuthPhoneVerified(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["verified"]
    phone_verified_at: datetime

    @classmethod
    def from_dto(cls, dto: PhoneVerifiedDto) -> AuthPhoneVerified:
        return cls(outcome="verified", phone_verified_at=dto.phone_verified_at)


class AuthPhoneLinkRequired(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["link_confirmation_required"]
    link_token: str = Field(
        ...,
        min_length=32,
        max_length=128,
        description="Single use, valid 10 minutes (D-10); stored only as a hash.",
    )
    link_expires_at: datetime
    existing_account: PersonRef

    @classmethod
    def from_dto(cls, dto: PhoneLinkRequiredDto) -> AuthPhoneLinkRequired:
        return cls(
            outcome="link_confirmation_required",
            link_token=dto.link_token,
            link_expires_at=dto.link_expires_at,
            existing_account=PersonRef.from_value(dto.existing_account),
        )


AuthPhoneVerificationResponse = Annotated[
    AuthPhoneVerified | AuthPhoneLinkRequired, Field(discriminator="outcome")
]


def phone_verification_response(
    dto: PhoneVerificationResultDto,
) -> AuthPhoneVerified | AuthPhoneLinkRequired:
    if isinstance(dto, PhoneVerifiedDto):
        return AuthPhoneVerified.from_dto(dto)
    return AuthPhoneLinkRequired.from_dto(dto)


class AuthConfirmLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    link_token: str = Field(..., min_length=32, max_length=128)
    device: AuthDeviceInfo
