from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from app.common.contracts.legal_documents import LegalDocumentType
from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.common.pagination.schemas import BaseListRequest
from app.common.responses.person_ref import MediaImage
from app.modules.users.application.dto import (
    AcknowledgmentStateDto,
    CurrentUserDto,
    PendingConsentDto,
    RegisteredUserDto,
    RegisterUserCommand,
    UpdateSettingsCommand,
    UserDto,
    UserProfileDto,
)
from app.modules.users.domain.entities import AccountSettings, DocumentVersion
from app.modules.users.domain.enums import (
    FeedMode,
    InterfaceLanguage,
    UserRole,
    UserStatus,
)

_PHONE_NUMBER_PATTERN = r"^\+[1-9]\d{7,14}$"
_DIAL_CODE_PATTERN = r"^\+[1-9]\d{0,3}$"
_COUNTRY_CODE_PATTERN = r"^[A-Z]{2}$"
_LOCAL_PHONE_NUMBER_PATTERN = r"^\d{10}$"


class UserListRequest(BaseListRequest):
    status: UserStatus | None = None
    role: UserRole | None = None
    is_verified: bool | None = None
    is_profile_completed: bool | None = None
    created_at_from: datetime | None = None
    created_at_to: datetime | None = None
    search: str | None = Field(None, min_length=1, max_length=255)


class UserResponse(BaseModel):
    id: UUID
    email: EmailStr
    role: UserRole
    status: UserStatus
    is_verified: bool
    created_at: datetime
    is_user_data_uploaded: bool

    @classmethod
    def from_dto(cls, dto: UserDto) -> UserResponse:
        return cls(
            id=dto.id,
            email=dto.email,
            role=dto.role,
            status=dto.status,
            is_verified=dto.is_verified,
            created_at=dto.created_at,
            is_user_data_uploaded=dto.is_user_data_uploaded,
        )


class PhoneNumberRequest(BaseModel):
    country_code: str | None = Field(None, pattern=_COUNTRY_CODE_PATTERN)
    dial_code: str = Field(..., pattern=_DIAL_CODE_PATTERN)
    number: str = Field(..., pattern=_LOCAL_PHONE_NUMBER_PATTERN)


class CreateUserProfileRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=255)
    phone_number: PhoneNumberRequest | None = None


class UpdateUserProfileRequest(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=255)
    phone_number: PhoneNumberRequest | None = None

    @model_validator(mode="after")
    def ensure_any_field(self) -> UpdateUserProfileRequest:
        if not self.model_fields_set:
            raise ValueError("at_least_one_field_required")
        return self


class UserProfileResponse(BaseModel):
    user_id: UUID
    full_name: str
    phone_number: PhoneNumberRequest | None
    avatar_url: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None

    @classmethod
    def from_dto(cls, dto: UserProfileDto) -> UserProfileResponse:
        return cls(
            user_id=dto.user_id,
            full_name=dto.full_name,
            phone_number=(
                None
                if dto.phone_number is None
                else PhoneNumberRequest(
                    country_code=dto.phone_number.country_code,
                    dial_code=dto.phone_number.dial_code,
                    number=dto.phone_number.number,
                )
            ),
            avatar_url=dto.avatar_url,
            created_at=dto.created_at,
            updated_at=dto.updated_at,
            completed_at=dto.completed_at,
        )


# Contract schemas of `users_register_user` (users.yaml). Class names match the contract
# component names; the platform and document type enums are inlined (same values as the
# `ClientPlatform` and `LegalDocumentType` components).

SESSION_APP_VERSION_MAX_LENGTH = 32


class UserDocumentVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_type: LegalDocumentType
    version: str = Field(..., pattern=r"^\d+\.\d+$")


class UserRegistrationConsents(BaseModel):
    model_config = ConfigDict(extra="forbid")

    c1_granted: Literal[True] = Field(
        ..., description="Mandatory registration consent C1. Trace BRQ-01 S5.2, A13, R9, AC9."
    )
    c5_granted: bool = Field(
        ..., description="Optional marketing consent C5, unticked by default. Trace BRQ-01 R9."
    )
    documents: list[UserDocumentVersion] = Field(..., min_length=1, max_length=10)


class UserRegistrationDevice(BaseModel):
    """For the sessions list only; no install or hardware identifier (D-11)."""

    model_config = ConfigDict(extra="forbid")

    platform: Literal["ios", "android", "web"]
    device_label: str | None = Field(..., max_length=128)

    def to_session_device(self, app_version: str | None) -> SessionDevice:
        """`app_version` is the `X-App-Version` header; a value longer than the session column
        (32) is not stored rather than refused, as on the auth sign-in operations."""
        if app_version is not None and len(app_version) > SESSION_APP_VERSION_MAX_LENGTH:
            app_version = None
        return SessionDevice(
            platform=self.platform, device_label=self.device_label, app_version=app_version
        )


class UserRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registration_token: str = Field(..., min_length=32, max_length=128)
    consents: UserRegistrationConsents
    date_of_birth: date = Field(
        ..., description="Private, never shown publicly. Trace BRQ-01 R10, 4.7."
    )
    display_name: str = Field(
        ...,
        description="Trimmed before the length check. Trace BRQ-01 R11.",
        json_schema_extra={"minLength": 2, "maxLength": 40},
    )
    interest_ids: list[UUID] = Field(..., max_length=50, json_schema_extra={"uniqueItems": True})
    city_id: UUID
    device: UserRegistrationDevice

    @field_validator("interest_ids")
    @classmethod
    def _unique_interest_ids(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("interest_ids must be unique")
        return value

    def to_command(self, *, app_version: str | None, language: str) -> RegisterUserCommand:
        return RegisterUserCommand(
            registration_token=self.registration_token,
            c5_granted=self.consents.c5_granted,
            documents=tuple(
                DocumentVersion(document_type=document.document_type, version=document.version)
                for document in self.consents.documents
            ),
            date_of_birth=self.date_of_birth,
            display_name=self.display_name,
            interest_ids=tuple(self.interest_ids),
            city_id=self.city_id,
            device=self.device.to_session_device(app_version),
            language=language,
        )


class UserSessionTokens(BaseModel):
    """Issued through the auth SessionService port; same shape as auth tokens."""

    model_config = ConfigDict(extra="forbid")

    access_token: str
    refresh_token: str
    token_type: Literal["bearer"]
    access_expires_at: datetime
    refresh_expires_at: datetime

    @classmethod
    def from_issued(cls, tokens: IssuedTokens) -> UserSessionTokens:
        return cls(
            access_token=tokens.access_token,
            refresh_token=tokens.refresh_token,
            token_type="bearer",
            access_expires_at=tokens.access_expires_at,
            refresh_expires_at=tokens.refresh_expires_at,
        )


class UserRegistrationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    tokens: UserSessionTokens

    @classmethod
    def from_dto(cls, dto: RegisteredUserDto) -> UserRegistrationResponse:
        return cls(user_id=dto.user_id, tokens=UserSessionTokens.from_issued(dto.tokens))


# Contract schemas of `users_get_current_user`, `users_get_settings` and `users_update_settings`
# (users.yaml). The enums are inlined with the values of the contract components.

InterfaceLanguageValue = Literal["system", "ru", "kk", "en"]
LanguageValue = Literal["ru", "kk", "en"]
FeedModeValue = Literal["personalized", "non_personalized"]
AccountStatusValue = Literal["active", "suspended", "banned", "deletion_requested", "deleted"]
SignInMethodValue = Literal["phone", "apple", "google"]


class UserSettingsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    interface_language: InterfaceLanguageValue
    effective_language: LanguageValue
    feed_mode: FeedModeValue

    @classmethod
    def from_settings(cls, settings: AccountSettings) -> UserSettingsResponse:
        return cls(
            interface_language=settings.interface_language.value,
            effective_language=settings.effective_language.value,
            feed_mode=settings.feed_mode.value,
        )


class UserSettingsUpdateRequest(BaseModel):
    """At least one property; a property is never null (users.yaml `minProperties: 1`)."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"minProperties": 1})

    interface_language: InterfaceLanguageValue | SkipJsonSchema[None] = None
    feed_mode: FeedModeValue | SkipJsonSchema[None] = None

    @field_validator("interface_language", "feed_mode")
    @classmethod
    def _not_null(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("value must not be null")
        return value

    @model_validator(mode="after")
    def ensure_any_field(self) -> UserSettingsUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("at_least_one_field_required")
        return self

    def to_command(self, *, request_language: str) -> UpdateSettingsCommand:
        return UpdateSettingsCommand(
            interface_language=(
                None
                if self.interface_language is None
                else InterfaceLanguage(self.interface_language)
            ),
            feed_mode=None if self.feed_mode is None else FeedMode(self.feed_mode),
            request_language=request_language,
        )


class UserAcknowledgmentState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_current: bool = Field(
        ...,
        description=(
            "False → show the acknowledgment before the join / publication. Trace BRQ-01 AC15."
        ),
    )
    required_documents: list[UserDocumentVersion] = Field(
        ..., description="Current versions the acknowledgment links to (S6.1–S6.2)."
    )

    @classmethod
    def from_dto(cls, dto: AcknowledgmentStateDto) -> UserAcknowledgmentState:
        return cls(
            is_current=dto.is_current,
            required_documents=[
                UserDocumentVersion(document_type=document.document_type, version=document.version)
                for document in dto.required_documents
            ],
        )


class UserRiskAcknowledgments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participant: UserAcknowledgmentState
    organizer: UserAcknowledgmentState


class UserPendingConsent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consent_type: Literal["c1", "c2", "c5"]
    document: UserDocumentVersion
    title: str = Field(..., description="Localized document title.")
    effective_at: datetime
    document_id: UUID = Field(
        ..., description="Id for GET /v1/legal-documents/{document_id} (summary first)."
    )

    @classmethod
    def from_dto(cls, dto: PendingConsentDto) -> UserPendingConsent:
        return cls(
            consent_type=dto.consent_type.value,
            document=UserDocumentVersion(
                document_type=dto.document.document_type, version=dto.document.version
            ),
            title=dto.title,
            effective_at=dto.effective_at,
            document_id=dto.document_id,
        )


class UserAccountResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    status: AccountStatusValue
    display_name: str = Field(..., min_length=2, max_length=40)
    avatar: MediaImage | None
    phone: str | None = Field(
        ...,
        description="The user's own E.164 phone; null before phone verification. Owner only.",
    )
    phone_verified: bool = Field(
        ..., description="Required before the first join or publication. Trace BRQ-01 R6."
    )
    sign_in_methods: list[SignInMethodValue]
    settings: UserSettingsResponse
    risk_acknowledgments: UserRiskAcknowledgments
    pending_consents: list[UserPendingConsent] = Field(
        ...,
        description="Non-empty → show the re-consent screen. Trace BRQ-01 A22, BRQ-14 A3.",
    )
    is_commercial: bool
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: CurrentUserDto) -> UserAccountResponse:
        return cls(
            user_id=dto.user_id,
            status=dto.status.value,
            display_name=dto.display_name,
            avatar=None,
            phone=dto.phone,
            phone_verified=dto.phone_verified,
            sign_in_methods=list(dto.sign_in_methods),
            settings=UserSettingsResponse.from_settings(dto.settings),
            risk_acknowledgments=UserRiskAcknowledgments(
                participant=UserAcknowledgmentState.from_dto(dto.participant_acknowledgment),
                organizer=UserAcknowledgmentState.from_dto(dto.organizer_acknowledgment),
            ),
            pending_consents=[UserPendingConsent.from_dto(item) for item in dto.pending_consents],
            is_commercial=dto.is_commercial,
            created_at=dto.created_at,
        )
