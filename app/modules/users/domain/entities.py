from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.common.contracts.legal_documents import LegalDocumentType
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    AcknowledgmentType,
    AgeReviewStatus,
    CommercialSetBy,
    ConsentMethod,
    ConsentType,
    DataExportSource,
    DataExportStatus,
    DataSubjectRequestKind,
    DataSubjectRequestStatus,
    DeletionEventReason,
    DeletionReason,
    DeletionSource,
    DeletionStatus,
    FeedMode,
    Gender,
    HoldReleaseCause,
    IdentityFlagReason,
    InterfaceLanguage,
    Language,
    ReceivedVia,
    SpokenLanguage,
    StatusChangeCause,
    UserRole,
    UserStatus,
)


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


@dataclass(frozen=True, slots=True)
class DocumentVersion:
    """A legal document version shown with a consent (users.md §2.2 `documents`)."""

    document_type: LegalDocumentType
    version: str


@dataclass(frozen=True, slots=True)
class NewAppUser:
    """The users row registration inserts (users.md §2.1); the status keeps its default."""

    display_name: str
    date_of_birth: date
    city_id: UUID
    interest_ids: tuple[UUID, ...]
    effective_language: str


@dataclass(frozen=True, slots=True)
class NewConsentRecord:
    """An append-only consent record (users.md §2.2)."""

    consent_type: ConsentType
    granted: bool
    documents: tuple[DocumentVersion, ...]
    method: ConsentMethod


@dataclass(frozen=True, slots=True)
class ConsentRecord:
    """A stored consent record; the latest row of a type is the consent's state (users.md
    §2.2). `reset_notice_seen_at` is set only on a C5 `text_changed` row (BRQ-10 A8)."""

    id: UUID
    user_id: UUID
    consent_type: ConsentType
    granted: bool
    documents: tuple[DocumentVersion, ...]
    method: ConsentMethod
    recorded_at: datetime
    reset_notice_seen_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class NewIdentityFlag:
    """A 30-day flag on an identity hash (users.md §2.4)."""

    identity_hash: str
    reason: IdentityFlagReason
    flagged_until: datetime
    first_date_of_birth: date | None
    user_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class IdentityFlag:
    id: UUID
    identity_hash: str
    reason: IdentityFlagReason
    flagged_until: datetime
    first_date_of_birth: date | None
    user_id: UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class AgeReview:
    """A retried registration with another date of birth, queued for a moderator (§2.5)."""

    id: UUID
    flag_id: UUID
    identity_hash: str
    attempted_date_of_birth: date
    status: AgeReviewStatus
    created_at: datetime


@dataclass(frozen=True, slots=True)
class IdentityFlagExpiry:
    """What `users.expire_identity_flags` deleted in one run."""

    age_reviews_deleted: int
    flags_deleted: int


@dataclass(frozen=True, slots=True)
class AccountSettings:
    """The language and feed settings of an account (users.md §2.1; BRQ-02 4.7, R11)."""

    interface_language: InterfaceLanguage
    effective_language: Language
    feed_mode: FeedMode


@dataclass(frozen=True, slots=True)
class SettingsChange:
    """The settings columns to write; a `None` field keeps its stored value."""

    interface_language: InterfaceLanguage | None = None
    effective_language: Language | None = None
    feed_mode: FeedMode | None = None


@dataclass(frozen=True, slots=True)
class AppAccount:
    """The users row the current-account and settings operations read (users.md §2.1)."""

    user_id: UUID
    status: UserStatus
    display_name: str | None
    settings: AccountSettings
    is_commercial: bool
    created_at: datetime
    avatar_media_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class Acknowledgment:
    """A risk acknowledgment of one document set (users.md §2.3)."""

    type: AcknowledgmentType
    documents: tuple[DocumentVersion, ...]
    accepted_at: datetime


@dataclass(frozen=True, slots=True)
class NewAcknowledgment:
    """A risk acknowledgment to store once per (user, type, `documents_key`) (users.md §2.3)."""

    type: AcknowledgmentType
    documents: tuple[DocumentVersion, ...]
    documents_key: str


@dataclass(frozen=True, slots=True)
class AppProfile:
    """The profile columns of a users row (users.md §2.1; BRQ-02 4.7).

    `display_name` and `city_id` are `None` only for a staff row or after erasure.
    """

    user_id: UUID
    role: UserRole
    status: UserStatus
    display_name: str | None
    gender: Gender | None
    city_id: UUID | None
    interest_ids: tuple[UUID, ...]
    spoken_languages: tuple[SpokenLanguage, ...]
    avatar_media_id: UUID | None
    cover_media_id: UUID | None
    is_commercial: bool
    commercial_set_by: CommercialSetBy | None
    created_at: datetime
    commercial_set_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ProfileChange:
    """The profile columns to write; a `None` field keeps its stored value. `gender` is
    nullable, so it is written only when `is_gender_set`."""

    display_name: str | None = None
    interest_ids: tuple[UUID, ...] | None = None
    spoken_languages: tuple[SpokenLanguage, ...] | None = None
    city_id: UUID | None = None
    is_gender_set: bool = False
    gender: Gender | None = None


@dataclass(frozen=True, slots=True)
class CommercialChange:
    """The Commercial badge as it is written (users.md §2.1; BRQ-02 S7, R9)."""

    is_commercial: bool
    set_by: CommercialSetBy
    set_at: datetime


@dataclass(frozen=True, slots=True)
class Person:
    """The columns of a users row behind a person reference (`_ports.md` `PersonReader`)."""

    user_id: UUID
    display_name: str | None
    avatar_media_id: UUID | None
    status: UserStatus
    is_commercial: bool


@dataclass(frozen=True, slots=True)
class NewAccountDeletion:
    """A deletion request to insert with sign-in already blocked (users.md §2.6): `verified_at`
    and `sign_in_blocked_at` equal `requested_at`, and the status is `sign_in_blocked`."""

    source: DeletionSource
    reason: DeletionReason
    requested_at: datetime
    due_on: date
    actor_id: UUID | None = None
    verified_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AccountDeletion:
    """A stored deletion request (users.md §2.6); its id is the `source_ref` of the hold."""

    id: UUID
    user_id: UUID
    source: DeletionSource
    reason: DeletionReason
    requested_at: datetime
    verified_at: datetime | None
    sign_in_blocked_at: datetime | None
    due_on: date
    status: DeletionStatus
    held_scopes: tuple[HeldScope, ...] = ()
    completed_at: datetime | None = None
    actor_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class LegalHold:
    """An active legal hold on part of a user's data (users.md §2.7)."""

    id: UUID
    held_module: str
    held_object_type: str
    held_object_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class HeldScope:
    """Data an erasure leaves in place: one item of `held_scopes` of `users.user.deleted` v2
    (`_events.md`). Empty `object_ids` means every object of that type of the user."""

    hold_id: UUID
    module: str
    object_type: str
    object_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class AccountErasure:
    """What one erasure did (users.md §7 `users.process_account_deletions`)."""

    user_id: UUID
    deleted_at: datetime
    status: DeletionStatus
    held_scopes: tuple[HeldScope, ...]


@dataclass(frozen=True, slots=True)
class AccountDeletionsRun:
    """The counts of one run of `users.process_account_deletions`."""

    erased: int
    partially_held: int
    skipped: int
    failed: int
    due_soon: int


@dataclass(frozen=True, slots=True)
class DeletionRequested:
    """The facts of `users.user.deletion_requested` v1 (`_events.md`)."""

    user_id: UUID
    requested_at: datetime
    scheduled_for: date
    reason: DeletionEventReason


@dataclass(frozen=True, slots=True)
class DeletionPreview:
    """What a deletion will remove, shown before the user confirms (BRQ-02 S5.1)."""

    future_organized_events: int
    notified_participants: int
    active_joins: int
    waitlist_entries: int
    erasure_working_days: int


@dataclass(frozen=True, slots=True)
class NewDataExport:
    """A data export request to insert in `preparing` (users.md §2.8)."""

    source: DataExportSource
    requested_at: datetime
    due_on: date
    actor_id: UUID | None = None
    verified_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class DataExport:
    """A stored data export request and its file (users.md §2.8). Its id is also the
    `request_id` of the `users.export.*` events."""

    id: UUID
    user_id: UUID
    source: DataExportSource
    status: DataExportStatus
    requested_at: datetime
    due_on: date
    ready_at: datetime | None
    link_expires_at: datetime | None
    object_key: str | None
    size_bytes: int | None
    attempts: int


@dataclass(frozen=True, slots=True)
class DataExportFile:
    """The built file of an export, as it is recorded when the export becomes `ready`."""

    object_key: str
    size_bytes: int
    ready_at: datetime
    link_expires_at: datetime


@dataclass(frozen=True, slots=True)
class ExportedAccount:
    """The users row as the data export shows it to its owner (users.md §2.1; BRQ-02 S6.1).
    Every personal field is `None` or empty once the account is erased (`is_deleted`)."""

    user_id: UUID
    display_name: str | None
    date_of_birth: date | None
    gender: Gender | None
    city_id: UUID | None
    interest_ids: tuple[UUID, ...]
    spoken_languages: tuple[SpokenLanguage, ...]
    is_commercial: bool
    commercial_set_by: CommercialSetBy | None
    created_at: datetime
    settings: AccountSettings
    is_deleted: bool


@dataclass(frozen=True, slots=True)
class DataExportsExpiry:
    """What one run of `users.expire_data_exports` did."""

    expired: int
    failed: int = 0


@dataclass(frozen=True, slots=True)
class AdminUserSearch:
    """The filters of the staff user list (BRQ-13 S3 step 1). `user_ids` is `None` for no id
    restriction; `display_name` is a case-insensitive substring; `staff` selects staff rows
    instead of app users."""

    user_ids: tuple[UUID, ...] | None = None
    display_name: str | None = None
    statuses: tuple[UserStatus, ...] = ()
    staff: bool = False


@dataclass(frozen=True, slots=True)
class AdminUserRow:
    """One row of the staff user list; the phone is read through `IdentityReader`."""

    user_id: UUID
    role: UserRole
    status: UserStatus
    display_name: str | None
    avatar_media_id: UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class AdminUserRecord:
    """The users row behind the staff profile (users.md §2.1). `city_id` and the profile fields
    are `None` for a staff row or after erasure."""

    user_id: UUID
    role: UserRole
    status: UserStatus
    status_until: datetime | None
    status_reason_code: str | None
    status_case_id: UUID | None
    display_name: str | None
    avatar_media_id: UUID | None
    cover_media_id: UUID | None
    city_id: UUID | None
    interface_language: InterfaceLanguage
    is_commercial: bool
    commercial_set_by: CommercialSetBy | None
    deletion_due_on: date | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class StaffRef:
    """A staff member named in an admin view (`AdminStaffRef`)."""

    user_id: UUID
    display_name: str | None
    role: UserRole


@dataclass(frozen=True, slots=True)
class AdminLegalHoldRecord:
    """A legal hold as the staff profile shows it (users.md §2.7)."""

    id: UUID
    user_id: UUID
    reason: str
    case_id: UUID | None
    placed_by: UUID
    placed_at: datetime
    released_at: datetime | None
    released_by: UUID | None


@dataclass(frozen=True, slots=True)
class AdminAgeReviewRecord:
    """An age review with the dates of its flag, as staff see it (users.md §2.4, §2.5). The
    dates exist only until the purge 30 days after the decision."""

    id: UUID
    flag_id: UUID
    status: AgeReviewStatus
    first_date_of_birth: date | None
    attempted_date_of_birth: date
    flagged_until: datetime
    created_at: datetime
    decided_at: datetime | None
    decided_by: UUID | None
    decision_note: str | None


@dataclass(frozen=True, slots=True)
class AgeReviewDecision:
    """A staff decision on an open age review."""

    status: AgeReviewStatus
    decided_at: datetime
    decided_by: UUID
    note: str


@dataclass(frozen=True, slots=True)
class NewLegalHold:
    """A legal hold to insert (users.md §2.7). The held module, object type and ids name the
    related data; they are NOT NULL, so a hold without a case names the account (DEC-C2)."""

    reason: str
    case_id: UUID | None
    placed_by: UUID
    placed_at: datetime
    scope: str
    held_module: str
    held_object_type: str
    held_object_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class StaffRow:
    """The users row of a staff member (role is not `user`), read under lock for a change."""

    user_id: UUID
    role: UserRole
    status: UserStatus
    display_name: str | None
    authorization_version: int
    created_at: datetime


@dataclass(frozen=True, slots=True)
class NewDataSubjectRequest:
    """A request registered by staff, before the code is sent (users.md §2.9)."""

    kind: DataSubjectRequestKind
    received_via: ReceivedVia
    received_at: datetime
    note: str | None
    created_by: UUID
    created_at: datetime


@dataclass(frozen=True, slots=True)
class DataSubjectRequest:
    """A stored data-subject request. `due_on` is the due date of the export or deletion it
    started (10 and 15 working days from the execution), `None` before it is executed."""

    id: UUID
    user_id: UUID
    kind: DataSubjectRequestKind
    status: DataSubjectRequestStatus
    received_via: ReceivedVia
    received_at: datetime
    note: str | None
    challenge_id: UUID | None
    verification_sent_at: datetime | None
    verification_expires_at: datetime | None
    verified_at: datetime | None
    executed_at: datetime | None
    export_id: UUID | None
    deletion_id: UUID | None
    failed_attempts: int
    created_by: UUID
    created_at: datetime
    due_on: date | None = None


@dataclass(frozen=True, slots=True)
class HoldLabel:
    """What the staff deletion monitor shows of a legal hold behind a held scope (DEC-C8): its
    scope label, the reason it was placed for and the case it names."""

    hold_id: UUID
    scope: str
    reason: str
    case_id: UUID | None
