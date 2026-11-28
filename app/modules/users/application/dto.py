from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.catalogs import CatalogItemValue, CatalogReader
from app.common.contracts.identity import IdentityProvider
from app.common.contracts.media import MediaImageValue, MediaReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.common.pagination.schemas import PaginationMeta
from app.modules.users.domain.entities import (
    AccountSettings,
    DocumentVersion,
    PhoneNumber,
    User,
    UserProfile,
)
from app.modules.users.domain.enums import (
    AcknowledgmentType,
    CommercialSetBy,
    ConsentMethod,
    ConsentType,
    DataExportStatus,
    DeletionReason,
    FeedMode,
    Gender,
    InterfaceLanguage,
    SpokenLanguage,
    UserRole,
    UserStatus,
)


@dataclass(slots=True)
class UserDto:
    id: UUID
    email: str
    role: UserRole
    status: UserStatus
    is_verified: bool
    created_at: datetime
    is_user_data_uploaded: bool

    @classmethod
    def from_entity(cls, user: User) -> UserDto:
        return cls(
            id=user.id,
            email=user.email,
            role=user.role,
            status=user.status,
            is_verified=user.is_verified,
            created_at=user.created_at,
            is_user_data_uploaded=user.is_user_data_uploaded,
        )


@dataclass(slots=True)
class UsersPageDto:
    items: list[UserDto]
    pagination: PaginationMeta


@dataclass(slots=True)
class UserProfileDto:
    user_id: UUID
    full_name: str
    phone_number: PhoneNumber | None
    avatar_url: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None

    @classmethod
    def from_entity(cls, profile: UserProfile) -> UserProfileDto:
        return cls(
            user_id=profile.user_id,
            full_name=profile.full_name,
            phone_number=profile.phone_number,
            avatar_url=profile.avatar_url,
            created_at=profile.created_at,
            updated_at=profile.updated_at,
            completed_at=profile.completed_at,
        )


@dataclass(frozen=True, slots=True)
class RegisterUserCommand:
    """`users_register_user` input; `language` is the request's resolved language."""

    registration_token: str
    c5_granted: bool
    documents: tuple[DocumentVersion, ...]
    date_of_birth: date
    display_name: str
    interest_ids: tuple[UUID, ...]
    city_id: UUID
    device: SessionDevice
    language: str


@dataclass(frozen=True, slots=True)
class RegisteredUserDto:
    user_id: UUID
    tokens: IssuedTokens


@dataclass(frozen=True, slots=True)
class AcknowledgmentStateDto:
    """Whether the acknowledgment of a type is current, and the versions it links to."""

    is_current: bool
    required_documents: tuple[DocumentVersion, ...]


@dataclass(frozen=True, slots=True)
class PendingConsentDto:
    """A consent document the user must accept again (users.md §2.2)."""

    consent_type: ConsentType
    document: DocumentVersion
    title: str
    effective_at: datetime
    document_id: UUID


@dataclass(frozen=True, slots=True)
class ConsentStateDto:
    """The state of one consent type: its latest record, or `granted = False` without one."""

    granted: bool
    documents: tuple[DocumentVersion, ...]
    changed_at: datetime | None
    method: ConsentMethod | None
    reset_due_to_text_change: bool


@dataclass(frozen=True, slots=True)
class ConsentsDto:
    """`users_get_consents` / `users_record_consent` output (users.yaml)."""

    c1: ConsentStateDto
    c2: ConsentStateDto
    c5: ConsentStateDto
    marketing_max_sends_per_7_days: int
    pending_consents: tuple[PendingConsentDto, ...]


@dataclass(frozen=True, slots=True)
class RecordConsentCommand:
    """`users_record_consent` input; `language` is the request's resolved language."""

    consent_type: ConsentType
    granted: bool
    method: ConsentMethod
    documents: tuple[DocumentVersion, ...]
    language: str


@dataclass(frozen=True, slots=True)
class AcceptAcknowledgmentCommand:
    """`users_accept_risk_acknowledgment` input (`accepted` is `true` by the schema)."""

    type: AcknowledgmentType
    documents: tuple[DocumentVersion, ...]


@dataclass(frozen=True, slots=True)
class DocumentTookEffect:
    """The fields of `legal_documents.document.took_effect` v1 users reads (users.md §6.2)."""

    document_type: str
    version: str
    requires_reconsent: bool


@dataclass(frozen=True, slots=True)
class CurrentUserDto:
    """`users_get_current_user` output; `avatar` is always null until the media epic."""

    user_id: UUID
    status: UserStatus
    display_name: str
    phone: str | None
    phone_verified: bool
    sign_in_methods: tuple[IdentityProvider, ...]
    settings: AccountSettings
    participant_acknowledgment: AcknowledgmentStateDto
    organizer_acknowledgment: AcknowledgmentStateDto
    pending_consents: tuple[PendingConsentDto, ...]
    is_commercial: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class UpdateSettingsCommand:
    """`users_update_settings` input; a `None` field is not in the request.
    `request_language` is the request's resolved language."""

    interface_language: InterfaceLanguage | None
    feed_mode: FeedMode | None
    request_language: str


@dataclass(frozen=True, slots=True)
class ProfileSources:
    """The read ports a profile is composed from (users.yaml; BRQ-02 R2, R3, R15)."""

    catalogs: CatalogReader
    media: MediaReader
    organizer_stats: OrganizerEventStatsReader
    attendance_stats: AttendanceStatsReader


@dataclass(frozen=True, slots=True)
class ReputationDto:
    """Shown only once the person has held a recorded event (BRQ-02 S2.1)."""

    events_held: int
    attendance_rate_percent: int | None
    cancellations_90d: int
    force_majeure_cancellations_90d: int


@dataclass(frozen=True, slots=True)
class ProfileStatsDto:
    events_created: int
    events_attended: int
    reputation: ReputationDto | None


@dataclass(frozen=True, slots=True)
class ProfileFactsDto:
    """What other modules contribute to a profile: localized catalog names, images, stats."""

    city: CatalogItemValue
    interests: tuple[CatalogItemValue, ...]
    avatar: MediaImageValue | None
    cover: MediaImageValue | None
    stats: ProfileStatsDto


@dataclass(frozen=True, slots=True)
class ReliabilityRestrictionDto:
    since: datetime
    reason: str
    decision_id: UUID
    appeal_status: str | None


@dataclass(frozen=True, slots=True)
class ReliabilityDto:
    """The owner's own reliability (BRQ-02 S3, R4); never shown to anyone else."""

    percent: int | None
    confirmations_counted: int
    restriction: ReliabilityRestrictionDto | None


@dataclass(frozen=True, slots=True)
class PublicProfileDto:
    """`users_get_public_profile` output: no phone, date of birth, age, gender or
    reliability (BRQ-02 R1, AC1)."""

    user_id: UUID
    display_name: str
    avatar: MediaImageValue | None
    cover: MediaImageValue | None
    interests: tuple[CatalogItemValue, ...]
    spoken_languages: tuple[SpokenLanguage, ...]
    city: CatalogItemValue
    months_on_platform: int
    is_commercial: bool
    stats: ProfileStatsDto


@dataclass(frozen=True, slots=True)
class OwnProfileDto:
    """`users_get_own_profile` output: the public view plus the owner-only parts."""

    public: PublicProfileDto
    commercial_set_by: CommercialSetBy | None
    gender: Gender | None
    reliability: ReliabilityDto


@dataclass(frozen=True, slots=True)
class UpdateProfileCommand:
    """`users_update_own_profile` input; a `None` field is not in the request. `gender` is
    nullable, so it is changed only when `is_gender_set`. `language` is the request's
    resolved language."""

    display_name: str | None
    interest_ids: tuple[UUID, ...] | None
    spoken_languages: tuple[SpokenLanguage, ...] | None
    city_id: UUID | None
    is_gender_set: bool
    gender: Gender | None
    language: str


@dataclass(frozen=True, slots=True)
class RequestAccountDeletionCommand:
    """`users_request_account_deletion` input (`confirmed` is `true` by the schema); `reason`
    is `user_request` or `consent_withdrawn`."""

    reason: DeletionReason


@dataclass(frozen=True, slots=True)
class AccountDeletionDto:
    """`users_request_account_deletion` output (users.yaml `UserDeletionResponse`)."""

    status: UserStatus
    requested_at: datetime
    deletion_due_on: date


@dataclass(frozen=True, slots=True)
class DataExportDto:
    """One data export as its owner sees it (users.yaml `UserDataExportResponse`)."""

    export_id: UUID
    status: DataExportStatus
    requested_at: datetime
    due_on: date
    ready_at: datetime | None
    link_expires_at: datetime | None
    next_request_available_at: datetime


@dataclass(frozen=True, slots=True)
class RequestedDataExportDto:
    """`users_request_data_export` output: `is_new` is false when the export of the last 24
    hours is returned instead of a new one."""

    export: DataExportDto
    is_new: bool


@dataclass(frozen=True, slots=True)
class DataExportDownloadDto:
    """`users_get_data_export_download` output (users.yaml `UserDataExportDownloadResponse`)."""

    url: str
    url_expires_at: datetime
    size_bytes: int


@dataclass(frozen=True, slots=True)
class ModerationActionApplied:
    """The fields of `reports.moderation_action.applied` v3 users reads (users.md §6.2)."""

    action_id: UUID
    case_id: UUID | None
    action_type: str
    target_type: str
    target_id: UUID
    rule_code: str | None
    is_suspected_minor: bool
    starts_at: datetime
    ends_at: datetime | None
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class ModerationHoldEnd:
    """What `reports.moderation_action.reverted` v2 and `ended` v2 tell users: the action whose
    hold is released, and the account it targeted."""

    source_ref: UUID
    target_type: str
    target_id: UUID


@dataclass(frozen=True, slots=True)
class AgeCheckDecision:
    """`reports.age_check.expired` v1 or `confirmed` v1: the account is a minor."""

    action_id: UUID
    user_id: UUID


@dataclass(frozen=True, slots=True)
class HoldReleaseResult:
    """What a `reverted` / `ended` event did: a hold was released, and the status changed."""

    released: bool
    status_changed: bool
