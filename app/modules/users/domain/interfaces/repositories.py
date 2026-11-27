from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from app.common.authorization.repositories import AuthorizationIdentityRepository
from app.common.pagination.schemas import SortingMethod
from app.modules.users.domain.entities import (
    AccountHold,
    Acknowledgment,
    AgeReview,
    AppAccount,
    AppProfile,
    CommercialChange,
    ConsentRecord,
    DerivedAccountStatus,
    HoldRelease,
    IdentityFlag,
    LockedAccount,
    NewAccountHold,
    NewAppUser,
    NewConsentRecord,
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
