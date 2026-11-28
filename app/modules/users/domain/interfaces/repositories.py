from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from app.common.authorization.repositories import AuthorizationIdentityRepository
from app.common.pagination.schemas import SortingMethod
from app.modules.users.domain.entities import (
    AccountDeletion,
    AccountHold,
    Acknowledgment,
    AgeReview,
    AppAccount,
    AppProfile,
    CommercialChange,
    ConsentRecord,
    DataExport,
    DataExportFile,
    DerivedAccountStatus,
    ExportedAccount,
    HeldScope,
    HoldRelease,
    IdentityFlag,
    LegalHold,
    LockedAccount,
    NewAccountDeletion,
    NewAccountHold,
    NewAcknowledgment,
    NewAppUser,
    NewConsentRecord,
    NewDataExport,
    NewIdentityFlag,
    Person,
    PhoneNumber,
    ProfileChange,
    SettingsChange,
    User,
    UserPreferences,
    UserProfile,
)
from app.modules.users.domain.enums import (
    AcknowledgmentType,
    ConsentType,
    DeletionStatus,
    UserLanguage,
    UserRole,
    UserStatus,
    UserTheme,
)


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class UserRepository(AuthorizationIdentityRepository, Protocol):
    async def get_by_email(self, email: str) -> User | None: ...

    async def get_by_id(self, user_id: UUID) -> User | None: ...

    async def get_or_create(self, email: str, now: datetime, role: UserRole) -> User: ...

    async def set_verified(self, user_id: UUID, value: bool) -> None: ...

    async def count_users(
        self,
        *,
        role: UserRole | None = None,
        status: UserStatus | None = None,
        is_verified: bool | None = None,
        is_profile_completed: bool | None = None,
        created_at_from: datetime | None = None,
        created_at_to: datetime | None = None,
        search: str | None = None,
    ) -> int: ...

    async def list_users(
        self,
        *,
        offset: int,
        limit: int,
        role: UserRole | None = None,
        status: UserStatus | None = None,
        is_verified: bool | None = None,
        is_profile_completed: bool | None = None,
        created_at_from: datetime | None = None,
        created_at_to: datetime | None = None,
        search: str | None = None,
        sort_key: str = "created_at",
        sorting_method: SortingMethod = SortingMethod.DESC,
    ) -> list[User]: ...

    async def update_role(self, user_id: UUID, role: UserRole) -> User | None: ...

    async def get_profile(self, user_id: UUID) -> UserProfile | None: ...

    async def create_profile(
        self,
        *,
        user_id: UUID,
        full_name: str,
        phone_number: PhoneNumber | None,
        now: datetime,
    ) -> UserProfile: ...

    async def update_avatar(
        self,
        *,
        user_id: UUID,
        avatar_url: str,
        avatar_object_key: str,
        now: datetime,
    ) -> UserProfile | None: ...

    async def clear_avatar(self, *, user_id: UUID, now: datetime) -> UserProfile | None: ...

    async def get_preferences(self, user_id: UUID) -> UserPreferences | None: ...

    async def create_preferences(
        self,
        *,
        user_id: UUID,
        language: UserLanguage,
        theme: UserTheme,
        push_notifications_enabled: bool,
        email_notifications_enabled: bool,
        marketing_notifications_enabled: bool,
        now: datetime,
    ) -> UserPreferences: ...

    async def update_preferences(
        self,
        *,
        user_id: UUID,
        language: UserLanguage | None,
        theme: UserTheme | None,
        push_notifications_enabled: bool | None,
        email_notifications_enabled: bool | None,
        marketing_notifications_enabled: bool | None,
        now: datetime,
    ) -> UserPreferences | None: ...


class AccountHoldRepository(Protocol):
    """Account holds and the derived status columns of `users` (AD-10; users.md §2.1a).

    `write_derived_status` is the only write of `status`, `status_until`, `status_reason_code`
    and `status_case_id`; only `apply_account_hold` calls it.
    """

    async def lock_accounts(self, user_ids: Collection[UUID]) -> Mapping[UUID, LockedAccount]:
        """Locks the existing users rows (`FOR UPDATE`, ascending id); unknown ids are left out."""
        ...

    async def insert_hold(
        self, user_id: UUID, hold: NewAccountHold, now: datetime
    ) -> AccountHold | None:
        """Inserts the hold; `None` when a hold with the same unique key already exists."""
        ...

    async def release_hold(
        self, user_id: UUID, release: HoldRelease, now: datetime
    ) -> AccountHold | None:
        """Releases the user's unreleased `suspension` / `ban` hold with that `source_ref`;
        `None` when there is none. A `deletion`, `age_check` or `merge` hold is never released."""
        ...

    async def list_active_holds(self, user_id: UUID, now: datetime) -> Sequence[AccountHold]: ...

    async def write_derived_status(
        self, user_id: UUID, derived: DerivedAccountStatus, now: datetime
    ) -> int:
        """Writes the derived columns, bumps `authorization_version` and returns the new one."""
        ...


class AccountDeletionRepository(Protocol):
    """Deletion requests, the legal holds an erasure reads, and the deletion and erasure
    columns of `users` (users.md §2.1, §2.6, §2.7)."""

    async def insert_deletion(
        self, user_id: UUID, deletion: NewAccountDeletion
    ) -> AccountDeletion | None:
        """Inserts the request in `sign_in_blocked` with `verified_at` and `sign_in_blocked_at`
        equal to `requested_at`; `None` when the user already has a request that is not
        `completed` (the unique open deletion per user), and nothing is written."""
        ...

    async def set_deletion_dates(
        self, user_id: UUID, *, requested_at: datetime, due_on: date, now: datetime
    ) -> None:
        """Writes `deletion_requested_at`, `deletion_due_on` and `updated_at`; never a derived
        status column."""
        ...

    async def list_sign_in_blocked(
        self, *, limit: int, after: AccountDeletion | None = None
    ) -> Sequence[AccountDeletion]:
        """The `sign_in_blocked` requests, oldest `due_on` first (then id), at most `limit`,
        starting after the request `after` in that order. Takes no lock."""
        ...

    async def lock_sign_in_blocked(self, deletion_id: UUID) -> AccountDeletion | None:
        """Re-reads the request under `FOR UPDATE SKIP LOCKED`; `None` when it is no longer
        `sign_in_blocked`, does not exist, or another transaction holds it."""
        ...

    async def list_active_legal_holds(self, user_id: UUID) -> Sequence[LegalHold]:
        """The user's legal holds that are not released, oldest first."""
        ...

    async def set_deleted_at(self, user_id: UUID, deleted_at: datetime) -> None:
        """Writes `deleted_at` and `updated_at`; never a derived status column. The caller
        recomputes the status next."""
        ...

    async def clear_personal_fields(self, user_id: UUID, now: datetime) -> None:
        """Clears the fields of users.md §2.1 "Erasure": `display_name`, `date_of_birth`,
        `gender`, `city_id`, `interest_ids`, `spoken_languages`, `avatar_media_id` and
        `cover_media_id`. `ck_users_app_profile` allows it only once the status is `deleted`."""
        ...

    async def finish_deletion(
        self,
        deletion_id: UUID,
        *,
        status: DeletionStatus,
        held_scopes: Sequence[HeldScope],
        completed_at: datetime | None,
    ) -> None:
        """Ends a request: `completed` with `completed_at`, or `partially_held` with its
        `held_scopes` (users.md §2.6)."""
        ...


class RegistrationRepository(Protocol):
    """The rows registration writes for a new account (users.md §2.1, §2.2)."""

    async def insert_app_user(self, user: NewAppUser, now: datetime) -> UUID:
        """Inserts a role-`user` row with `interface_language = system`; the status keeps its
        column default. Returns the new id."""
        ...

    async def insert_consent_record(
        self, user_id: UUID, record: NewConsentRecord, now: datetime
    ) -> ConsentRecord:
        """Appends a consent record recorded at `now`; records are never updated."""
        ...


class IdentityFlagRepository(Protocol):
    """Identity flags and the age-review queue (users.md §2.4, §2.5)."""

    async def get_active_flag(self, identity_hash: str, now: datetime) -> IdentityFlag | None:
        """The flag of the hash whose `flagged_until` is after `now` and latest, or `None`."""
        ...

    async def insert_flag(self, flag: NewIdentityFlag, now: datetime) -> IdentityFlag: ...

    async def insert_age_review(
        self, flag: IdentityFlag, attempted_date_of_birth: date, now: datetime
    ) -> AgeReview:
        """Queues an `open` review of a retried registration under the flag."""
        ...

    async def has_open_age_review(self, flag_id: UUID, attempted_date_of_birth: date) -> bool:
        """Whether the flag has an `open` review of that date of birth."""
        ...

    async def delete_age_reviews_decided_before(self, cutoff: datetime) -> int:
        """Deletes the reviews decided before `cutoff`, with their dates; returns the count."""
        ...

    async def delete_unreviewed_flags_expired_by(self, now: datetime) -> int:
        """Deletes the flags whose `flagged_until` is not after `now` and that no review
        references, with their dates; returns the count."""
        ...


class AccountRepository(Protocol):
    """The account row, its settings and profile, its latest consent records and
    acknowledgments (users.md §2.1–§2.3)."""

    async def get_account(self, user_id: UUID) -> AppAccount | None: ...

    async def get_latest_consent_record(
        self, user_id: UUID, consent_type: ConsentType
    ) -> ConsentRecord | None:
        """The latest record of the type by `recorded_at`, or `None`."""
        ...

    async def get_latest_acknowledgments(
        self, user_id: UUID
    ) -> Mapping[AcknowledgmentType, Acknowledgment]:
        """The latest row of each type by `accepted_at`; a type without a row is left out."""
        ...

    async def update_settings(self, user_id: UUID, change: SettingsChange, now: datetime) -> None:
        """Writes the non-`None` fields of `change` and `updated_at`; writes nothing when every
        field is `None`."""
        ...

    async def get_profile(self, user_id: UUID) -> AppProfile | None: ...

    async def lock_profile(self, user_id: UUID) -> AppProfile | None:
        """The profile read under `FOR UPDATE`, or `None` for an unknown id."""
        ...

    async def update_profile(self, user_id: UUID, change: ProfileChange, now: datetime) -> None:
        """Writes the set fields of `change` and `updated_at`; writes nothing when no field is
        set. Avatar and cover are never written here."""
        ...

    async def update_commercial(
        self, user_id: UUID, change: CommercialChange, now: datetime
    ) -> None:
        """Writes `is_commercial`, `commercial_set_by`, `commercial_set_at` and `updated_at`."""
        ...


class ConsentRepository(Protocol):
    """Consent records and risk acknowledgments (users.md §2.2, §2.3).

    Consent records are append-only: the only update is `mark_reset_notice_seen`. The state of
    a consent type is its latest row by `recorded_at` (then id).
    """

    async def get_latest_consent_records(
        self, user_id: UUID
    ) -> Mapping[ConsentType, ConsentRecord]:
        """The latest record of each type; a type without a record is left out."""
        ...

    async def insert_consent_record(
        self, user_id: UUID, record: NewConsentRecord, now: datetime
    ) -> ConsentRecord:
        """Appends a consent record recorded at `now`."""
        ...

    async def insert_consent_record_if_latest(
        self, latest: ConsentRecord, record: NewConsentRecord, now: datetime
    ) -> ConsentRecord | None:
        """Appends `record` for the user of `latest` in one statement, only while `latest` is
        still the newest row of its consent type for that user; `None` when a newer row exists
        and nothing was written."""
        ...

    async def mark_reset_notice_seen(self, record_id: UUID, now: datetime) -> None:
        """Sets `reset_notice_seen_at` of the record when it is a C5 `text_changed` row and the
        column is still null; any other row is left untouched."""
        ...

    async def list_latest_granted_c5_records(
        self, after_user_id: UUID | None, limit: int
    ) -> Sequence[ConsentRecord]:
        """The latest C5 record of each user whose latest C5 is granted, ordered by `user_id`,
        starting after `after_user_id` (keyset paging); at most `limit` rows."""
        ...

    async def get_marketing_consents(self, user_ids: Collection[UUID]) -> Mapping[UUID, bool]:
        """Every requested id: whether its latest C5 record is granted (unknown ids: `False`)."""
        ...

    async def list_marketing_consenting_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        """Active role-`user` accounts whose latest C5 is granted, ordered by id."""
        ...

    async def get_latest_acknowledgments(
        self, user_id: UUID
    ) -> Mapping[AcknowledgmentType, Acknowledgment]:
        """The latest row of each type by `accepted_at`; a type without a row is left out."""
        ...

    async def list_consent_records(self, user_id: UUID) -> Sequence[ConsentRecord]:
        """The whole consent history of the user, oldest first (`recorded_at`, then id)."""
        ...

    async def list_acknowledgments(self, user_id: UUID) -> Sequence[Acknowledgment]:
        """Every acknowledgment of the user, oldest first (`accepted_at`, then id)."""
        ...

    async def insert_or_get_acknowledgment(
        self, user_id: UUID, acknowledgment: NewAcknowledgment, now: datetime
    ) -> Acknowledgment:
        """Inserts the acknowledgment, or returns the stored row with the same (user, type,
        `documents_key`) without a second insert."""
        ...


class PeopleRepository(Protocol):
    """The users rows behind person references (`_ports.md` `PersonReader`)."""

    async def get_people(self, user_ids: Collection[UUID]) -> Sequence[Person]:
        """The rows of the known ids; unknown ids are left out."""
        ...

    async def search_people(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[Person], int]:
        """Active role-`user` rows whose display name contains the trimmed `query`
        (case-insensitive, `%` and `_` matched literally), ordered by trigram similarity, then id;
        with the total count of matches. An empty query gives `([], 0)`; a negative `offset` or a
        `limit` below 1 raises `ValueError`."""
        ...


class DataExportRepository(Protocol):
    """Data export requests (users.md §2.8) and the account row an export shows."""

    async def lock_user_exports(self, user_id: UUID) -> None:
        """Takes a transaction-level lock on the user's export requests, so two requests of one
        user decide the 24-hour rule one after the other."""
        ...

    async def get_latest(self, user_id: UUID) -> DataExport | None:
        """The user's export with the latest `requested_at` (then id), or `None`."""
        ...

    async def insert(self, user_id: UUID, export: NewDataExport) -> DataExport:
        """Inserts the request in `preparing` with no attempts."""
        ...

    async def get(self, export_id: UUID) -> DataExport | None: ...

    async def lock(self, export_id: UUID) -> DataExport | None:
        """The export read under `FOR UPDATE`, or `None` for an unknown id."""
        ...

    async def bump_attempts(self, export_id: UUID) -> int:
        """Adds one to `attempts` and returns the new count."""
        ...

    async def mark_ready(self, export_id: UUID, file: DataExportFile) -> None:
        """Sets `ready` with `ready_at`, `link_expires_at`, `object_key` and `size_bytes`."""
        ...

    async def lock_link_expired(
        self, now: datetime, *, limit: int, after: DataExport | None = None
    ) -> Sequence[DataExport]:
        """The `ready` exports whose `link_expires_at` is not after `now`, oldest link first
        (then id), at most `limit`, under `FOR UPDATE SKIP LOCKED`. With `after`, only those
        that come after that export in this order. The locks last until the caller ends its
        transaction."""
        ...

    async def mark_expired(self, export_id: UUID) -> None:
        """Sets `expired` and clears `object_key`."""
        ...

    async def get_exported_account(self, user_id: UUID) -> ExportedAccount | None:
        """The users row as its owner's export shows it, or `None` for an unknown id."""
        ...
