from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from app.common.admin.paging import build_admin_page
from app.common.authorization.exceptions import localized_status_reason
from app.common.contracts.legal_documents import LegalDocumentType
from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.common.localization.service import translate
from app.common.pagination.schemas import PaginationMeta, PaginationParams
from app.common.responses.catalog_item import CatalogItem
from app.common.responses.person_ref import MediaImage
from app.common.responses.staff_ref import AdminStaffRef, AdminUserRoleValue
from app.modules.users.application.dto import (
    AcceptAcknowledgmentCommand,
    AccountDeletionDto,
    AcknowledgmentStateDto,
    AdminAccountDeletionDto,
    AdminAccountDeletionPageDto,
    AdminAgeReviewDto,
    AdminAgeReviewPageDto,
    AdminCommercialBadgeDto,
    AdminDataSubjectRequestDto,
    AdminDataSubjectRequestPageDto,
    AdminHeldScopeDto,
    AdminLegalHoldDto,
    AdminStaffAccountCreatedDto,
    AdminStaffAccountDto,
    AdminStaffAccountPageDto,
    AdminStaffSetupLinkDto,
    AdminUserListItemDto,
    AdminUserPageDto,
    AdminUserProfileDto,
    AdminUserStatsDto,
    ConsentsDto,
    ConsentStateDto,
    CurrentUserDto,
    DataExportDownloadDto,
    DataExportDto,
    OwnProfileDto,
    PendingConsentDto,
    ProfileStatsDto,
    PublicProfileDto,
    RecordConsentCommand,
    RegisteredUserDto,
    RegisterUserCommand,
    ReliabilityDto,
    RequestAccountDeletionCommand,
    UpdateProfileCommand,
    UpdateSettingsCommand,
)
from app.modules.users.domain.entities import (
    AccountSettings,
    Acknowledgment,
    ConsentRecord,
    DeletionPreview,
    DocumentVersion,
)
from app.modules.users.domain.enums import (
    AcknowledgmentType,
    ConsentMethod,
    ConsentType,
    DeletionReason,
    FeedMode,
    Gender,
    InterfaceLanguage,
    SpokenLanguage,
    UserStatus,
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
            avatar=None if dto.avatar is None else MediaImage.from_value(dto.avatar),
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


# Contract schemas of `users_get_own_profile`, `users_update_own_profile`,
# `users_set_commercial_status` and `users_get_public_profile` (users.yaml). The enums are inlined
# with the values of the `SpokenLanguage` and `UserGender` components.

SpokenLanguageValue = Literal["ru", "kk", "en", "other"]


class UserGender(StrEnum):
    """Private, self-declared; used only for gender-restricted events. Decision Q-GENDER."""

    FEMALE = "female"
    MALE = "male"


CommercialSetByValue = Literal["user", "moderator"]
INTEREST_IDS_MAX_ITEMS = 50
AppealStatusValue = Literal["under_review", "upheld", "rejected"]


class UserReputation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events_held: int = Field(..., ge=1, description="Recorded events held, lifetime.")
    attendance_rate_percent: int | None = Field(
        ..., ge=0, le=100, description="Null below 3 recorded events. Trace BRQ-02 R3."
    )
    cancellations_90d: int = Field(..., ge=0)
    force_majeure_cancellations_90d: int = Field(..., ge=0)


class UserProfileStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events_created: int = Field(..., ge=0)
    events_attended: int = Field(..., ge=0)
    reputation: UserReputation | None = Field(
        ..., description="Null when the person holds no recorded event. Trace BRQ-02 S1.2."
    )

    @classmethod
    def from_dto(cls, dto: ProfileStatsDto) -> UserProfileStats:
        reputation = dto.reputation
        return cls(
            events_created=dto.events_created,
            events_attended=dto.events_attended,
            reputation=(
                None
                if reputation is None
                else UserReputation(
                    events_held=reputation.events_held,
                    attendance_rate_percent=reputation.attendance_rate_percent,
                    cancellations_90d=reputation.cancellations_90d,
                    force_majeure_cancellations_90d=reputation.force_majeure_cancellations_90d,
                )
            ),
        )


class UserCommercialState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_commercial: bool
    set_by: CommercialSetByValue | None


class UserReliabilityRestriction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    since: datetime
    reason: str = Field(..., description="Localized reason with metric and threshold.")
    decision_id: UUID
    appeal_status: AppealStatusValue | None


class UserReliability(BaseModel):
    """Owner only; never shown to anyone else. Trace BRQ-02 S3, R1, R4."""

    model_config = ConfigDict(extra="forbid")

    percent: int | None = Field(..., ge=0, le=100)
    confirmations_counted: int = Field(..., ge=0, le=10)
    restriction: UserReliabilityRestriction | None

    @classmethod
    def from_dto(cls, dto: ReliabilityDto) -> UserReliability:
        restriction = dto.restriction
        return cls(
            percent=dto.percent,
            confirmations_counted=dto.confirmations_counted,
            restriction=(
                None
                if restriction is None
                else UserReliabilityRestriction(
                    since=restriction.since,
                    reason=restriction.reason,
                    decision_id=restriction.decision_id,
                    appeal_status=cast(AppealStatusValue | None, restriction.appeal_status),
                )
            ),
        )


class UserPublicProfileResponse(BaseModel):
    """Never carries phone, date of birth, age, e-mail, location, gender or reliability.
    Trace BRQ-02 R1, AC1."""

    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str = Field(..., min_length=2, max_length=40)
    avatar: MediaImage | None
    cover: MediaImage | None
    interests: list[CatalogItem]
    spoken_languages: list[SpokenLanguageValue]
    city: CatalogItem
    months_on_platform: int = Field(..., ge=0)
    is_commercial: bool = Field(..., description='Show "Commercial". Trace BRQ-02 S1.2, R9.')
    stats: UserProfileStats

    @classmethod
    def from_dto(cls, dto: PublicProfileDto) -> UserPublicProfileResponse:
        return cls(
            user_id=dto.user_id,
            display_name=dto.display_name,
            avatar=None if dto.avatar is None else MediaImage.from_value(dto.avatar),
            cover=None if dto.cover is None else MediaImage.from_value(dto.cover),
            interests=[CatalogItem.from_value(item) for item in dto.interests],
            spoken_languages=[language.value for language in dto.spoken_languages],
            city=CatalogItem.from_value(dto.city),
            months_on_platform=dto.months_on_platform,
            is_commercial=dto.is_commercial,
            stats=UserProfileStats.from_dto(dto.stats),
        )


class UserOwnProfileResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str = Field(..., min_length=2, max_length=40)
    avatar: MediaImage | None
    cover: MediaImage | None = Field(
        ..., description="Null → default mountain cover. Trace BRQ-02 A15, A16, AC12."
    )
    interests: list[CatalogItem]
    spoken_languages: list[SpokenLanguageValue]
    city: CatalogItem
    months_on_platform: int = Field(..., ge=0)
    commercial: UserCommercialState
    gender: UserGender | None
    stats: UserProfileStats
    reliability: UserReliability

    @classmethod
    def from_dto(cls, dto: OwnProfileDto) -> UserOwnProfileResponse:
        public = UserPublicProfileResponse.from_dto(dto.public)
        return cls(
            user_id=public.user_id,
            display_name=public.display_name,
            avatar=public.avatar,
            cover=public.cover,
            interests=public.interests,
            spoken_languages=public.spoken_languages,
            city=public.city,
            months_on_platform=public.months_on_platform,
            commercial=UserCommercialState(
                is_commercial=public.is_commercial,
                set_by=None if dto.commercial_set_by is None else dto.commercial_set_by.value,
            ),
            gender=None if dto.gender is None else UserGender(dto.gender.value),
            stats=public.stats,
            reliability=UserReliability.from_dto(dto.reliability),
        )


class UserProfileUpdateRequest(BaseModel):
    """At least one property (users.yaml `minProperties: 1`). Only `gender` may be null; the
    display name is trimmed before its 2-40 check (INVALID_DISPLAY_NAME)."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"minProperties": 1})

    display_name: str | SkipJsonSchema[None] = Field(
        None, json_schema_extra={"minLength": 2, "maxLength": 40}
    )
    interest_ids: list[UUID] | SkipJsonSchema[None] = Field(
        None, json_schema_extra={"maxItems": INTEREST_IDS_MAX_ITEMS, "uniqueItems": True}
    )
    spoken_languages: list[SpokenLanguageValue] | SkipJsonSchema[None] = Field(
        None, json_schema_extra={"uniqueItems": True}
    )
    city_id: UUID | SkipJsonSchema[None] = None
    gender: UserGender | None = None

    @field_validator("display_name", "interest_ids", "spoken_languages", "city_id")
    @classmethod
    def _not_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("value must not be null")
        return value

    @field_validator("interest_ids", "spoken_languages")
    @classmethod
    def _unique_items(cls, value: list[Any]) -> list[Any]:
        if len(set(value)) != len(value):
            raise ValueError("items must be unique")
        return value

    @field_validator("interest_ids")
    @classmethod
    def _at_most_fifty_interests(cls, value: list[UUID]) -> list[UUID]:
        if len(value) > INTEREST_IDS_MAX_ITEMS:
            raise ValueError("too many items")
        return value

    @model_validator(mode="after")
    def ensure_any_field(self) -> UserProfileUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("at_least_one_field_required")
        return self

    def to_command(self, *, language: str) -> UpdateProfileCommand:
        return UpdateProfileCommand(
            display_name=self.display_name,
            interest_ids=None if self.interest_ids is None else tuple(self.interest_ids),
            spoken_languages=(
                None
                if self.spoken_languages is None
                else tuple(SpokenLanguage(value) for value in self.spoken_languages)
            ),
            city_id=self.city_id,
            is_gender_set="gender" in self.model_fields_set,
            gender=None if self.gender is None else Gender(self.gender),
            language=language,
        )


class UserCommercialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_commercial: bool


class UserPhotoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: UUID = Field(
        ..., description="A ready media object owned by the user, purpose avatar or cover."
    )


def _document_versions(documents: tuple[DocumentVersion, ...]) -> list[UserDocumentVersion]:
    return [
        UserDocumentVersion(document_type=document.document_type, version=document.version)
        for document in documents
    ]


def _documents(documents: list[UserDocumentVersion]) -> tuple[DocumentVersion, ...]:
    return tuple(
        DocumentVersion(document_type=document.document_type, version=document.version)
        for document in documents
    )


class UserConsentMethod(StrEnum):
    """How the consent was given or withdrawn. push_link = "turn off" on a marketing push
    (BRQ-10 S2 step 3); text_changed = C5 closed by the system after a material change of its
    text (BRQ-10 A8). Trace BRQ-01 4.7, BRQ-14 AC6."""

    REGISTRATION = "registration"
    SETTINGS = "settings"
    PUSH_LINK = "push_link"
    RE_CONSENT = "re_consent"
    TEXT_CHANGED = "text_changed"
    DELETION = "deletion"


class UserConsentState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    granted: bool
    reset_due_to_text_change: bool = Field(
        ...,
        description=(
            "C5 only: true when the consent was closed because its text changed materially and "
            "the user has not yet seen the explanation; always false for C1 and C2. "
            "Trace BRQ-10 A8."
        ),
    )
    documents: list[UserDocumentVersion]
    changed_at: datetime | None
    method: UserConsentMethod | None

    @classmethod
    def from_dto(cls, dto: ConsentStateDto) -> UserConsentState:
        return cls(
            granted=dto.granted,
            reset_due_to_text_change=dto.reset_due_to_text_change,
            documents=_document_versions(dto.documents),
            changed_at=dto.changed_at,
            method=None if dto.method is None else UserConsentMethod(dto.method.value),
        )


class UserConsentsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    c1: UserConsentState
    c2: UserConsentState
    c5: UserConsentState
    marketing_max_sends_per_7_days: Literal[2] = Field(
        ..., description="Frequency shown in the C5 switch description. Trace BRQ-10 R3."
    )
    pending_consents: list[UserPendingConsent]

    @classmethod
    def from_dto(cls, dto: ConsentsDto) -> UserConsentsResponse:
        return cls(
            c1=UserConsentState.from_dto(dto.c1),
            c2=UserConsentState.from_dto(dto.c2),
            c5=UserConsentState.from_dto(dto.c5),
            marketing_max_sends_per_7_days=cast(Literal[2], dto.marketing_max_sends_per_7_days),
            pending_consents=[UserPendingConsent.from_dto(item) for item in dto.pending_consents],
        )


class UserConsentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consent_type: Literal["c1", "c2", "c5"]
    granted: bool
    method: Literal["settings", "push_link", "re_consent"] = Field(
        ..., description="Where the change was made. Trace BRQ-02 R6, BRQ-10 S2 step 3."
    )
    documents: list[UserDocumentVersion] = Field(
        ...,
        max_length=10,
        description="Versions shown on the consent screen; required when granting. Trace BRQ-02 R6.",
    )

    def to_command(self, *, language: str) -> RecordConsentCommand:
        return RecordConsentCommand(
            consent_type=ConsentType(self.consent_type),
            granted=self.granted,
            method=ConsentMethod(self.method),
            documents=_documents(self.documents),
            language=language,
        )


class UserAcknowledgmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["participant", "organizer"]
    accepted: Literal[True] = Field(
        ..., description="The required checkbox. Trace BRQ-01 S6.2, A21."
    )
    documents: list[UserDocumentVersion] = Field(..., min_length=1, max_length=5)

    def to_command(self) -> AcceptAcknowledgmentCommand:
        return AcceptAcknowledgmentCommand(
            type=AcknowledgmentType(self.type), documents=_documents(self.documents)
        )


class UserAcknowledgmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["participant", "organizer"]
    accepted_at: datetime
    documents: list[UserDocumentVersion]

    @classmethod
    def from_entity(cls, acknowledgment: Acknowledgment) -> UserAcknowledgmentResponse:
        return cls(
            type=acknowledgment.type.value,
            accepted_at=acknowledgment.accepted_at,
            documents=_document_versions(acknowledgment.documents),
        )


class UserDeletionPreviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    future_organized_events: int = Field(
        ..., ge=0, description="Future events that will be cancelled. Trace BRQ-02 S5.1."
    )
    notified_participants: int = Field(
        ..., ge=0, description="Participants of those events who will be notified."
    )
    active_joins: int = Field(..., ge=0)
    waitlist_entries: int = Field(..., ge=0)
    erasure_working_days: Literal[15] = Field(..., description="Trace BRQ-02 R7.")

    @classmethod
    def from_entity(cls, preview: DeletionPreview) -> UserDeletionPreviewResponse:
        return cls(
            future_organized_events=preview.future_organized_events,
            notified_participants=preview.notified_participants,
            active_joins=preview.active_joins,
            waitlist_entries=preview.waitlist_entries,
            erasure_working_days=cast(Literal[15], preview.erasure_working_days),
        )


class UserDeletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: Literal[True]
    reason: Literal["user_request", "consent_withdrawn"] = Field(
        ..., description="consent_withdrawn records the C1 withdrawal. Trace BRQ-02 A7."
    )

    @field_validator("confirmed", mode="before")
    @classmethod
    def _strictly_true(cls, value: object) -> object:
        """Only the JSON boolean `true`: `1`, `1.0` and `"true"` are not a confirmation."""
        if value is not True:
            raise ValueError("confirmed must be true")
        return value

    def to_command(self) -> RequestAccountDeletionCommand:
        return RequestAccountDeletionCommand(reason=DeletionReason(self.reason))


class UserDeletionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: AccountStatusValue
    requested_at: datetime
    deletion_due_on: date = Field(
        ...,
        description="Requested + 15 working days (Kazakhstan calendar). Trace BRQ-02 R7.",
    )

    @classmethod
    def from_dto(cls, dto: AccountDeletionDto) -> UserDeletionResponse:
        return cls(
            status=dto.status.value,
            requested_at=dto.requested_at,
            deletion_due_on=dto.deletion_due_on,
        )


class UserDataExportStatus(StrEnum):
    """Trace BRQ-02 4.6 Export."""

    PREPARING = "preparing"
    READY = "ready"
    EXPIRED = "expired"


class UserDataExportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    export_id: UUID
    status: UserDataExportStatus
    requested_at: datetime
    due_on: date = Field(..., description="Requested + 15 working days. Trace BRQ-02 S6.2.")
    ready_at: datetime | None
    link_expires_at: datetime | None = Field(..., description="Ready + 7 days. Trace BRQ-02 S6.3.")
    next_request_available_at: datetime = Field(
        ..., description="Requested + 24 h. Trace BRQ-02 R8, A12."
    )

    @classmethod
    def from_dto(cls, dto: DataExportDto) -> UserDataExportResponse:
        return cls(
            export_id=dto.export_id,
            status=UserDataExportStatus(dto.status.value),
            requested_at=dto.requested_at,
            due_on=dto.due_on,
            ready_at=dto.ready_at,
            link_expires_at=dto.link_expires_at,
            next_request_available_at=dto.next_request_available_at,
        )


class UserDataExportDownloadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(..., json_schema_extra={"format": "uri"})
    url_expires_at: datetime
    size_bytes: int = Field(..., ge=0)

    @classmethod
    def from_dto(cls, dto: DataExportDownloadDto) -> UserDataExportDownloadResponse:
        return cls(url=dto.url, url_expires_at=dto.url_expires_at, size_bytes=dto.size_bytes)


# Contract schemas of the staff user search and profile (users.admin.yaml; BRQ-13 S3 steps 1-2).

AdminAccountStatus = Literal["active", "suspended", "banned", "deletion_requested", "deleted"]
AdminUserAccessReason = Literal[
    "case_review", "data_subject_request", "authority_request", "user_support", "legal_hold_review"
]
AdminUserSearchBy = Literal["auto", "phone", "display_name", "user_id", "event_id"]
AdminUserRoleKind = Literal["user", "staff"]
AdminSignInMethod = Literal["sms", "apple", "google"]

_SIGN_IN_METHOD_BY_PROVIDER: dict[str, AdminSignInMethod] = {
    "phone": "sms",
    "apple": "apple",
    "google": "google",
}
# The contract lists four consent methods; the two system methods read as their user-facing kin.
_CONSENT_METHOD_BY_STORED: dict[ConsentMethod, str] = {
    ConsentMethod.REGISTRATION: "registration",
    ConsentMethod.SETTINGS: "settings",
    ConsentMethod.PUSH_LINK: "settings",
    ConsentMethod.RE_CONSENT: "re_consent",
    ConsentMethod.TEXT_CHANGED: "re_consent",
    ConsentMethod.DELETION: "deletion",
}


class AdminUserListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str | None = Field(..., max_length=40, description="Null after erasure.")
    avatar: MediaImage | None
    phone_last4: str | None = Field(
        ...,
        pattern=r"^\d{4}$",
        description="Last 4 digits of the registered phone; null without a phone.",
    )
    status: AdminAccountStatus
    role: AdminUserRoleValue
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminUserListItemDto) -> AdminUserListItem:
        return cls(
            user_id=dto.user_id,
            display_name=dto.display_name,
            avatar=None if dto.avatar is None else MediaImage.from_value(dto.avatar),
            phone_last4=dto.phone_last4,
            status=dto.status.value,
            role=dto.role.value,
            created_at=dto.created_at,
        )


class AdminUserStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events_created: int = Field(..., ge=0)
    events_held: int = Field(..., ge=0)
    events_attended: int = Field(..., ge=0)
    cancellations_90d: int = Field(..., ge=0)
    attendance_rate_percent: int | None = Field(..., ge=0, le=100)
    reliability_percent: int | None = Field(..., ge=0, le=100)
    reliability_confirmations_counted: int = Field(..., ge=0, le=10)
    reliability_restricted: bool

    @classmethod
    def from_dto(cls, dto: AdminUserStatsDto) -> AdminUserStats:
        return cls(
            events_created=dto.events_created,
            events_held=dto.events_held,
            events_attended=dto.events_attended,
            cancellations_90d=dto.cancellations_90d,
            attendance_rate_percent=dto.attendance_rate_percent,
            reliability_percent=dto.reliability_percent,
            reliability_confirmations_counted=dto.reliability_confirmations_counted,
            reliability_restricted=dto.reliability_restricted,
        )


class AdminLegalHoldResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hold_id: UUID
    user_id: UUID
    reason: str = Field(..., min_length=5, max_length=500)
    case_id: UUID | None
    placed_by: AdminStaffRef
    placed_at: datetime
    released_at: datetime | None
    released_by: AdminStaffRef | None

    @classmethod
    def from_dto(cls, dto: AdminLegalHoldDto) -> AdminLegalHoldResponse:
        return cls(
            hold_id=dto.hold_id,
            user_id=dto.user_id,
            reason=dto.reason,
            case_id=dto.case_id,
            placed_by=AdminStaffRef.of(
                dto.placed_by.user_id, dto.placed_by.display_name, dto.placed_by.role.value
            ),
            placed_at=dto.placed_at,
            released_at=dto.released_at,
            released_by=(
                None
                if dto.released_by is None
                else AdminStaffRef.of(
                    dto.released_by.user_id,
                    dto.released_by.display_name,
                    dto.released_by.role.value,
                )
            ),
        )


class AdminUserConsentDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_type: LegalDocumentType
    version: str = Field(..., max_length=10)


class AdminUserConsentRecord(BaseModel):
    """One row of the consent history (C1, C2, C5). Trace BRQ-13 S3 step 2; BRQ-02 R6."""

    model_config = ConfigDict(extra="forbid")

    consent_type: Literal["c1", "c2", "c5"]
    granted: bool
    documents: list[AdminUserConsentDocument]
    method: Literal["registration", "settings", "re_consent", "deletion"]
    recorded_at: datetime

    @classmethod
    def from_record(cls, record: ConsentRecord) -> AdminUserConsentRecord:
        return cls(
            consent_type=record.consent_type.value,
            granted=record.granted,
            documents=[
                AdminUserConsentDocument(
                    document_type=document.document_type, version=document.version
                )
                for document in record.documents
            ],
            method=_CONSENT_METHOD_BY_STORED[record.method],  # type: ignore[arg-type]
            recorded_at=record.recorded_at,
        )


class AdminUserPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminUserListItem]
    pagination: PaginationMeta


class AdminUserProfileCommon(BaseModel):
    """Fields every staff audience sees; never the date of birth (BRQ-13 S3 step 2)."""

    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str | None = Field(..., max_length=40)
    avatar: MediaImage | None
    cover: MediaImage | None
    role: AdminUserRoleValue
    status: AdminAccountStatus
    status_until: datetime | None
    status_reason: str | None = Field(..., description="Localized reason of a suspension or ban.")
    status_case_id: UUID | None
    city: CatalogItem | None
    interface_language: Literal["system", "ru", "kk", "en"]
    is_commercial: bool
    commercial_set_by: Literal["user", "moderator"] | None
    sign_in_methods: list[AdminSignInMethod]
    phone_verified: bool
    deletion_due_on: date | None
    created_at: datetime
    stats: AdminUserStats
    legal_holds: list[AdminLegalHoldResponse]


class AdminUserProfileFullView(AdminUserProfileCommon):
    """Admin and super_admin view (BRQ-13 R7)."""

    view: Literal["full"]
    phone: str | None = Field(..., description="Full registered phone (E.164); Admin only (R7).")
    consents: list[AdminUserConsentRecord]


class AdminUserProfileCaseLinkedView(AdminUserProfileCommon):
    """Moderator view with a case link (BRQ-13 4.2, AC8)."""

    view: Literal["case_linked"]
    phone_last4: str | None = Field(..., pattern=r"^\d{4}$")
    consents: list[AdminUserConsentRecord]
    linked_case_id: UUID


class AdminUserProfileBasicView(AdminUserProfileCommon):
    """Support, and moderator without a case link; no consents, masked phone (BRQ-13 AC8)."""

    view: Literal["basic"]
    phone_last4: str | None = Field(..., pattern=r"^\d{4}$")


AdminUserProfileResponse = Annotated[
    AdminUserProfileFullView | AdminUserProfileCaseLinkedView | AdminUserProfileBasicView,
    Field(discriminator="view"),
]


def admin_user_page_response(
    page: AdminUserPageDto, params: PaginationParams
) -> AdminUserPageResponse:
    built = build_admin_page(
        [AdminUserListItem.from_dto(item) for item in page.items], params, page.total_items
    )
    return AdminUserPageResponse(items=built.items, pagination=built.pagination)


def admin_user_profile_response(
    dto: AdminUserProfileDto,
) -> AdminUserProfileFullView | AdminUserProfileCaseLinkedView | AdminUserProfileBasicView:
    common: dict[str, Any] = {
        "user_id": dto.user_id,
        "display_name": dto.display_name,
        "avatar": None if dto.avatar is None else MediaImage.from_value(dto.avatar),
        "cover": None if dto.cover is None else MediaImage.from_value(dto.cover),
        "role": dto.role.value,
        "status": dto.status.value,
        "status_until": dto.status_until,
        "status_reason": (
            localized_status_reason(dto.status_reason_code)
            if dto.status in (UserStatus.SUSPENDED, UserStatus.BANNED)
            else None
        ),
        "status_case_id": dto.status_case_id,
        "city": None if dto.city is None else CatalogItem.from_value(dto.city),
        "interface_language": dto.interface_language.value,
        "is_commercial": dto.is_commercial,
        "commercial_set_by": None if dto.commercial_set_by is None else dto.commercial_set_by.value,
        "sign_in_methods": [_SIGN_IN_METHOD_BY_PROVIDER[method] for method in dto.sign_in_methods],
        "phone_verified": dto.phone_verified,
        "deletion_due_on": dto.deletion_due_on,
        "created_at": dto.created_at,
        "stats": AdminUserStats.from_dto(dto.stats),
        "legal_holds": [AdminLegalHoldResponse.from_dto(hold) for hold in dto.legal_holds],
    }
    consents = [AdminUserConsentRecord.from_record(record) for record in dto.consents or ()]
    if dto.view == "full":
        return AdminUserProfileFullView(view="full", phone=dto.phone, consents=consents, **common)
    if dto.view == "case_linked" and dto.linked_case_id is not None:
        return AdminUserProfileCaseLinkedView(
            view="case_linked",
            phone_last4=dto.phone_last4,
            consents=consents,
            linked_case_id=dto.linked_case_id,
            **common,
        )
    return AdminUserProfileBasicView(view="basic", phone_last4=dto.phone_last4, **common)


# Contract schemas of the Commercial badge and age-review operations (users.admin.yaml; BRQ-02
# S7, A11; BRQ-01 A14, AC10).

AdminAgeReviewStatus = Literal["open", "refused", "allowed"]


class AdminUserCommercialBadgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_commercial: bool
    reason: str = Field(..., min_length=5, max_length=1000)


class AdminUserCommercialBadgeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    is_commercial: bool
    commercial_set_by: Literal["user", "moderator"] | None
    commercial_set_at: datetime | None

    @classmethod
    def from_dto(cls, dto: AdminCommercialBadgeDto) -> AdminUserCommercialBadgeResponse:
        return cls(
            user_id=dto.user_id,
            is_commercial=dto.is_commercial,
            commercial_set_by=None
            if dto.commercial_set_by is None
            else dto.commercial_set_by.value,
            commercial_set_at=dto.commercial_set_at,
        )


class AdminAgeReview(BaseModel):
    """A retry with another date of birth while the identity is flagged. The dates are shown to
    staff only and erased 30 days after the decision. Trace BRQ-01 A14, AC10."""

    model_config = ConfigDict(extra="forbid")

    review_id: UUID
    status: AdminAgeReviewStatus
    first_date_of_birth: date | None
    attempted_date_of_birth: date | None
    flagged_until: datetime
    created_at: datetime
    decided_at: datetime | None
    decided_by: AdminStaffRef | None
    decision_note: str | None = Field(..., max_length=500)

    @classmethod
    def from_dto(cls, dto: AdminAgeReviewDto) -> AdminAgeReview:
        decider = dto.decided_by
        return cls(
            review_id=dto.review_id,
            status=dto.status.value,
            first_date_of_birth=dto.first_date_of_birth,
            attempted_date_of_birth=dto.attempted_date_of_birth,
            flagged_until=dto.flagged_until,
            created_at=dto.created_at,
            decided_at=dto.decided_at,
            decided_by=(
                None
                if decider is None
                else AdminStaffRef.of(decider.user_id, decider.display_name, decider.role.value)
            ),
            decision_note=dto.decision_note,
        )


class AdminAgeReviewDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["refused", "allowed"]
    note: str = Field(..., min_length=5, max_length=500)


class AdminAgeReviewPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAgeReview]
    pagination: PaginationMeta


def admin_age_review_page_response(
    page: AdminAgeReviewPageDto, params: PaginationParams
) -> AdminAgeReviewPageResponse:
    built = build_admin_page(
        [AdminAgeReview.from_dto(item) for item in page.items], params, page.total_items
    )
    return AdminAgeReviewPageResponse(items=built.items, pagination=built.pagination)


# Contract schemas of the legal-hold operations (users.admin.yaml; BRQ-13 A11, R6).


class AdminLegalHoldCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(..., min_length=5, max_length=500)
    case_id: UUID | None = Field(
        ..., description="Reports case behind the hold, when there is one."
    )


class AdminReasonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(
        ..., min_length=5, max_length=1000, description="Logged with the action (BRQ-13 R6, R7)."
    )


# Contract schemas of the staff account operations (users.admin.yaml; BRQ-13 4.2, 4.3, A17, R11).

StaffRoleValue = Literal["super_admin", "admin", "moderator", "support"]
AdminStaffAccountState = Literal["invited", "active", "locked", "disabled"]


class AdminStaffAccount(BaseModel):
    """Trace BRQ-13 4.7 staffAccount (id, role, last sign-in; no MFA state)."""

    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str = Field(..., min_length=2, max_length=40)
    email: EmailStr = Field(..., max_length=254)
    role: StaffRoleValue
    is_emergency: bool
    account_state: AdminStaffAccountState
    last_sign_in_at: datetime | None
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminStaffAccountDto) -> AdminStaffAccount:
        return cls(
            user_id=dto.user_id,
            display_name=dto.display_name,
            email=dto.email,
            role=dto.role.value,  # type: ignore[arg-type]
            is_emergency=dto.is_emergency,
            account_state=dto.account_state,  # type: ignore[arg-type]
            last_sign_in_at=dto.last_sign_in_at,
            created_at=dto.created_at,
        )


class AdminStaffAccountPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminStaffAccount]
    pagination: PaginationMeta


def admin_staff_account_page_response(
    page: AdminStaffAccountPageDto, params: PaginationParams
) -> AdminStaffAccountPageResponse:
    built = build_admin_page(
        [AdminStaffAccount.from_dto(item) for item in page.items], params, page.total_items
    )
    return AdminStaffAccountPageResponse(items=built.items, pagination=built.pagination)


class AdminStaffAccountCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., max_length=254)
    display_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=2, max_length=40)
    ]
    role: StaffRoleValue
    is_emergency: bool = Field(
        ..., description="Emergency admin account (A17); only with role super_admin."
    )


class AdminStaffSetupLinkResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    setup_url: str = Field(
        ...,
        json_schema_extra={"format": "uri"},
        description=(
            "One-time password setup link "
            "`<admin origin>/#/sign-in/password-setup?token=<setup token>`; "
            "shown once, only its hash is stored."
        ),
    )
    expires_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminStaffSetupLinkDto) -> AdminStaffSetupLinkResponse:
        return cls(setup_url=dto.setup_url, expires_at=dto.expires_at)


class AdminStaffAccountCreatedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account: AdminStaffAccount
    setup: AdminStaffSetupLinkResponse

    @classmethod
    def from_dto(cls, dto: AdminStaffAccountCreatedDto) -> AdminStaffAccountCreatedResponse:
        return cls(
            account=AdminStaffAccount.from_dto(dto.account),
            setup=AdminStaffSetupLinkResponse.from_dto(dto.setup),
        )


class AdminStaffRoleChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: StaffRoleValue
    reason: str = Field(..., min_length=5, max_length=1000)


class AdminStaffSessionRevocationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revoked_sessions: int = Field(..., ge=0)


# Contract schemas of the data-subject request and deletion monitor operations
# (users.admin.yaml; BRQ-13 S3 step 3, A11, A12, R7, R8, 4.6).

AdminDataSubjectRequestKind = Literal["export", "deletion"]
AdminDataSubjectRequestStatus = Literal["awaiting_verification", "verified", "executed", "rejected"]
AdminDataSubjectRequestReceivedVia = Literal["email", "letter", "phone_call", "other"]
AdminAccountDeletionStatus = Literal["requested", "sign_in_blocked", "completed", "partially_held"]


class AdminDataSubjectRequestCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: AdminDataSubjectRequestKind
    received_via: AdminDataSubjectRequestReceivedVia
    received_at: datetime
    note: str | None = Field(..., max_length=1000)


class AdminDataSubjectRequestVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., pattern=r"^\d{6}$")


class AdminDataSubjectRequestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    user_id: UUID
    kind: AdminDataSubjectRequestKind
    status: AdminDataSubjectRequestStatus
    received_via: AdminDataSubjectRequestReceivedVia
    received_at: datetime
    note: str | None = Field(..., max_length=1000)
    verification_sent_at: datetime | None
    verification_expires_at: datetime | None
    verified_at: datetime | None
    executed_at: datetime | None
    due_on: date | None = Field(
        ..., description="Export 10 working days, deletion 15 working days from execution (R8)."
    )
    export_id: UUID | None
    deletion_id: UUID | None
    created_by: AdminStaffRef
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminDataSubjectRequestDto) -> AdminDataSubjectRequestResponse:
        request, creator = dto.request, dto.created_by
        return cls(
            request_id=request.id,
            user_id=request.user_id,
            kind=request.kind.value,
            status=request.status.value,
            received_via=request.received_via.value,
            received_at=request.received_at,
            note=request.note,
            verification_sent_at=request.verification_sent_at,
            verification_expires_at=request.verification_expires_at,
            verified_at=request.verified_at,
            executed_at=request.executed_at,
            due_on=request.due_on,
            export_id=request.export_id,
            deletion_id=request.deletion_id,
            created_by=AdminStaffRef.of(creator.user_id, creator.display_name, creator.role.value),
            created_at=request.created_at,
        )


class AdminDataSubjectRequestPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminDataSubjectRequestResponse]
    pagination: PaginationMeta


def admin_data_subject_request_page_response(
    page: AdminDataSubjectRequestPageDto, params: PaginationParams
) -> AdminDataSubjectRequestPageResponse:
    built = build_admin_page(
        [AdminDataSubjectRequestResponse.from_dto(item) for item in page.items],
        params,
        page.total_items,
    )
    return AdminDataSubjectRequestPageResponse(items=built.items, pagination=built.pagination)


class AdminAccountDeletionHeldScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: str = Field(..., max_length=100)
    reason: str = Field(..., max_length=500)
    case_id: UUID | None

    @classmethod
    def from_dto(cls, dto: AdminHeldScopeDto) -> AdminAccountDeletionHeldScope:
        return cls(
            scope=dto.scope,
            reason=dto.reason if dto.reason is not None else translate("held_scope_open_case"),
            case_id=dto.case_id,
        )


class AdminAccountDeletion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deletion_id: UUID
    user_id: UUID
    source: Literal["user", "staff"]
    reason: Literal["user_request", "consent_withdrawn", "data_subject_request", "under_age"]
    status: AdminAccountDeletionStatus
    requested_at: datetime
    verified_at: datetime | None
    sign_in_blocked_at: datetime | None
    due_on: date
    due_soon: bool
    completed_at: datetime | None
    held_scopes: list[AdminAccountDeletionHeldScope]
    executed_by: AdminStaffRef | None

    @classmethod
    def from_dto(cls, dto: AdminAccountDeletionDto) -> AdminAccountDeletion:
        deletion, executor = dto.deletion, dto.executed_by
        return cls(
            deletion_id=deletion.id,
            user_id=deletion.user_id,
            source=deletion.source.value,
            reason=deletion.reason.value,
            status=deletion.status.value,
            requested_at=deletion.requested_at,
            verified_at=deletion.verified_at,
            sign_in_blocked_at=deletion.sign_in_blocked_at,
            due_on=deletion.due_on,
            due_soon=dto.due_soon,
            completed_at=deletion.completed_at,
            held_scopes=[
                AdminAccountDeletionHeldScope.from_dto(scope) for scope in dto.held_scopes
            ],
            executed_by=(
                None
                if executor is None
                else AdminStaffRef.of(executor.user_id, executor.display_name, executor.role.value)
            ),
        )


class AdminAccountDeletionPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAccountDeletion]
    pagination: PaginationMeta


def admin_account_deletion_page_response(
    page: AdminAccountDeletionPageDto, params: PaginationParams
) -> AdminAccountDeletionPageResponse:
    built = build_admin_page(
        [AdminAccountDeletion.from_dto(item) for item in page.items], params, page.total_items
    )
    return AdminAccountDeletionPageResponse(items=built.items, pagination=built.pagination)
