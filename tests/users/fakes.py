"""In-memory doubles for users application tests."""

from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any, cast
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendance_stats import ProfileAttendanceStats
from app.common.contracts.automated_decisions import AutomatedDecisionInfo
from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.legal_documents import LegalDocumentType, LegalDocumentVersion
from app.common.contracts.media import MediaImageValue
from app.common.contracts.organizer_event_stats import OrganizerEventStats
from app.common.contracts.reliability import OwnReliability
from app.common.contracts.text_screening import ScreeningResult, ScreeningVerdict
from app.common.events.envelope import DomainEvent
from app.common.events.jobs import JobRequest
from app.common.exceptions.base import DependencyUnavailableError
from app.common.pagination.schemas import SortingMethod
from app.modules.users.application.dto import ProfileSources
from app.modules.users.domain.entities import (
    AccountDeletion,
    AccountHold,
    AccountSettings,
    Acknowledgment,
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
    LegalHold,
    LockedAccount,
    NewAccountDeletion,
    NewAccountHold,
    NewAcknowledgment,
    NewConsentRecord,
    NewDataExport,
    PhoneNumber,
    ProfileChange,
    SettingsChange,
    User,
    UserPreferences,
    UserProfile,
)
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AcknowledgmentType,
    CommercialSetBy,
    ConsentMethod,
    ConsentType,
    DataExportSource,
    DataExportStatus,
    DeletionReason,
    DeletionSource,
    DeletionStatus,
    FeedMode,
    Gender,
    InterfaceLanguage,
    SpokenLanguage,
    UserLanguage,
    UserRole,
    UserStatus,
    UserTheme,
)
from app.modules.users.domain.rules.account_status import RELEASABLE_HOLD_KINDS

DB_SESSION = cast(AsyncSession, object())


class UnitOfWorkSpy:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class SessionServiceSpy:
    """`SessionService` double: records the single revocation path (D-10)."""

    def __init__(self) -> None:
        self.revoked: list[tuple[object, UUID, str]] = []

    async def issue_session(self, session: object, user_id: UUID, device: object) -> object:
        raise AssertionError("not used by users")

    async def revoke_all_sessions(self, session: object, user_id: UUID, reason: str) -> int:
        self.revoked.append((session, user_id, reason))
        return 1


class AvatarStorageSpy:
    def __init__(self) -> None:
        self.deleted_keys: list[str] = []

    async def save_avatar(
        self,
        *,
        user_id: str,
        filename: str,
        content_type: str,
        content: bytes,
    ) -> tuple[str, str]:
        return (f"/uploads/avatars/{user_id}/{filename}", f"{user_id}/{filename}")

    async def delete_avatar(self, *, object_key: str) -> None:
        self.deleted_keys.append(object_key)


class UserRepositorySpy:
    def __init__(self, users: dict[UUID, User]) -> None:
        self.users = users
        self.profiles: dict[UUID, UserProfile] = {}
        self.preferences: dict[UUID, UserPreferences] = {}

    async def get_by_email(self, email: str) -> User | None:
        return next((user for user in self.users.values() if user.email == email), None)

    async def get_by_id(self, user_id: UUID) -> User | None:
        return self.users.get(user_id)

    async def get_or_create(self, email: str, now: datetime, role: UserRole) -> User:
        raise NotImplementedError

    async def set_verified(self, user_id: UUID, value: bool) -> None:
        raise NotImplementedError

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
    ) -> int:
        raise NotImplementedError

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
    ) -> list[User]:
        raise NotImplementedError

    async def update_role(self, user_id: UUID, role: UserRole) -> User | None:
        raise NotImplementedError

    async def get_profile(self, user_id: UUID) -> UserProfile | None:
        return self.profiles.get(user_id)

    async def create_profile(
        self,
        *,
        user_id: UUID,
        full_name: str,
        phone_number: PhoneNumber | None,
        now: datetime,
    ) -> UserProfile:
        profile = UserProfile(
            user_id=user_id,
            full_name=full_name,
            phone_number=phone_number,
            avatar_url=None,
            avatar_object_key=None,
            created_at=now,
            updated_at=now,
            completed_at=now,
        )
        self.profiles[user_id] = profile
        return profile

    async def update_avatar(
        self,
        *,
        user_id: UUID,
        avatar_url: str,
        avatar_object_key: str,
        now: datetime,
    ) -> UserProfile | None:
        profile = self.profiles.get(user_id)
        if profile is None:
            return None
        updated = UserProfile(
            user_id=profile.user_id,
            full_name=profile.full_name,
            phone_number=profile.phone_number,
            avatar_url=avatar_url,
            avatar_object_key=avatar_object_key,
            created_at=profile.created_at,
            updated_at=now,
            completed_at=profile.completed_at,
        )
        self.profiles[user_id] = updated
        return updated

    async def clear_avatar(self, *, user_id: UUID, now: datetime) -> UserProfile | None:
        profile = self.profiles.get(user_id)
        if profile is None:
            return None
        updated = UserProfile(
            user_id=profile.user_id,
            full_name=profile.full_name,
            phone_number=profile.phone_number,
            avatar_url=None,
            avatar_object_key=None,
            created_at=profile.created_at,
            updated_at=now,
            completed_at=profile.completed_at,
        )
        self.profiles[user_id] = updated
        return updated

    async def get_preferences(self, user_id: UUID) -> UserPreferences | None:
        return self.preferences.get(user_id)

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
    ) -> UserPreferences:
        preferences = UserPreferences(
            user_id=user_id,
            language=language,
            theme=theme,
            push_notifications_enabled=push_notifications_enabled,
            email_notifications_enabled=email_notifications_enabled,
            marketing_notifications_enabled=marketing_notifications_enabled,
            created_at=now,
            updated_at=now,
        )
        self.preferences[user_id] = preferences
        return preferences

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
    ) -> UserPreferences | None:
        preferences = self.preferences.get(user_id)
        if preferences is None:
            return None
        updated = UserPreferences(
            user_id=user_id,
            language=language or preferences.language,
            theme=theme or preferences.theme,
            push_notifications_enabled=(
                push_notifications_enabled
                if push_notifications_enabled is not None
                else preferences.push_notifications_enabled
            ),
            email_notifications_enabled=(
                email_notifications_enabled
                if email_notifications_enabled is not None
                else preferences.email_notifications_enabled
            ),
            marketing_notifications_enabled=(
                marketing_notifications_enabled
                if marketing_notifications_enabled is not None
                else preferences.marketing_notifications_enabled
            ),
            created_at=preferences.created_at,
            updated_at=now,
        )
        self.preferences[user_id] = updated
        return updated


def make_user(*, role: UserRole = UserRole.USER, status: UserStatus = UserStatus.ACTIVE) -> User:
    return User(
        id=uuid4(),
        email=f"{uuid4()}@example.com",
        role=role,
        status=status,
        is_verified=True,
        created_at=datetime.now(UTC),
    )


class SessionWithInfo:
    """Stands in for the `AsyncSession` where only `info` (after-commit callbacks) is used."""

    def __init__(self) -> None:
        self.info: dict[str, Any] = {}


class OutboxSpy:
    def __init__(self) -> None:
        self.events: list[DomainEvent] = []
        self.job_requests: list[JobRequest] = []

    async def emit(self, event: DomainEvent) -> object:
        self.events.append(event)
        return object()

    async def request_job(self, request: JobRequest) -> UUID:
        self.job_requests.append(request)
        return uuid4()


class AccountHoldRepositoryFake:
    """In-memory `AccountHoldRepository` over one table of accounts and holds."""

    def __init__(self) -> None:
        self.accounts: dict[UUID, LockedAccount] = {}
        self.holds: list[AccountHold] = []
        self.locked: list[list[UUID]] = []
        self.derived_writes: list[tuple[UUID, DerivedAccountStatus]] = []

    def add_account(
        self,
        *,
        role: UserRole = UserRole.USER,
        status: UserStatus = UserStatus.ACTIVE,
        deleted_at: datetime | None = None,
        authorization_version: int = 1,
    ) -> UUID:
        user_id = uuid4()
        self.accounts[user_id] = LockedAccount(
            user_id=user_id,
            role=role,
            derived=DerivedAccountStatus(status, None, None, None),
            authorization_version=authorization_version,
            deleted_at=deleted_at,
        )
        return user_id

    async def lock_accounts(self, user_ids: Collection[UUID]) -> Mapping[UUID, LockedAccount]:
        ordered = sorted(set(user_ids))
        self.locked.append(ordered)
        return {user_id: self.accounts[user_id] for user_id in ordered if user_id in self.accounts}

    async def insert_hold(
        self, user_id: UUID, hold: NewAccountHold, now: datetime
    ) -> AccountHold | None:
        duplicate = any(
            existing.kind == hold.kind
            and (
                (hold.kind == AccountHoldKind.MERGE and existing.user_id == user_id)
                or (
                    hold.kind != AccountHoldKind.MERGE
                    and hold.source_ref is not None
                    and existing.source_ref == hold.source_ref
                )
            )
            for existing in self.holds
        )
        if duplicate:
            return None
        created = AccountHold(
            hold_id=uuid4(),
            user_id=user_id,
            kind=hold.kind,
            source=hold.source,
            source_ref=hold.source_ref,
            reason_code=hold.reason_code,
            case_id=hold.case_id,
            starts_at=hold.starts_at,
            ends_at=hold.ends_at,
            created_at=now,
            released_at=None,
            release_cause=None,
        )
        self.holds.append(created)
        return created

    async def release_hold(
        self, user_id: UUID, release: HoldRelease, now: datetime
    ) -> AccountHold | None:
        for index, hold in enumerate(self.holds):
            if (
                hold.user_id == user_id
                and hold.source_ref == release.source_ref
                and hold.kind in RELEASABLE_HOLD_KINDS
                and hold.released_at is None
            ):
                released = replace(hold, released_at=now, release_cause=release.release_cause)
                self.holds[index] = released
                return released
        return None

    async def list_active_holds(self, user_id: UUID, now: datetime) -> Sequence[AccountHold]:
        return [
            hold
            for hold in self.holds
            if hold.user_id == user_id
            and hold.released_at is None
            and (hold.ends_at is None or hold.ends_at > now)
        ]

    async def write_derived_status(
        self, user_id: UUID, derived: DerivedAccountStatus, now: datetime
    ) -> int:
        account = self.accounts[user_id]
        version = account.authorization_version + 1
        self.accounts[user_id] = replace(account, derived=derived, authorization_version=version)
        self.derived_writes.append((user_id, derived))
        return version


class AccountRepositoryFake:
    """In-memory `AccountRepository`: one account, its C1 records and acknowledgments."""

    def __init__(
        self,
        account: AppAccount | None,
        *,
        c1_records: Sequence[ConsentRecord] = (),
        acknowledgments: Mapping[AcknowledgmentType, Acknowledgment] | None = None,
    ) -> None:
        self.account = account
        self.c1_records = list(c1_records)
        self.acknowledgments = dict(acknowledgments or {})
        self.setting_writes: list[SettingsChange] = []

    async def get_account(self, user_id: UUID) -> AppAccount | None:
        if self.account is None or self.account.user_id != user_id:
            return None
        return self.account

    async def get_latest_consent_record(
        self, user_id: UUID, consent_type: ConsentType
    ) -> ConsentRecord | None:
        records = [
            record
            for record in self.c1_records
            if record.user_id == user_id and record.consent_type is consent_type
        ]
        return max(records, key=lambda record: record.recorded_at, default=None)

    async def get_latest_acknowledgments(
        self, user_id: UUID
    ) -> Mapping[AcknowledgmentType, Acknowledgment]:
        return dict(self.acknowledgments)

    async def update_settings(self, user_id: UUID, change: SettingsChange, now: datetime) -> None:
        if change == SettingsChange():
            return
        self.setting_writes.append(change)
        assert self.account is not None
        settings = self.account.settings
        self.account = replace(
            self.account,
            settings=AccountSettings(
                interface_language=change.interface_language or settings.interface_language,
                effective_language=change.effective_language or settings.effective_language,
                feed_mode=change.feed_mode or settings.feed_mode,
            ),
        )


def make_app_account(
    *,
    status: UserStatus = UserStatus.ACTIVE,
    display_name: str | None = "Synthetic Person",
    interface_language: InterfaceLanguage = InterfaceLanguage.SYSTEM,
    effective_language: UserLanguage = UserLanguage.RU,
    feed_mode: FeedMode = FeedMode.PERSONALIZED,
) -> AppAccount:
    return AppAccount(
        user_id=uuid4(),
        status=status,
        display_name=display_name,
        settings=AccountSettings(
            interface_language=interface_language,
            effective_language=effective_language,
            feed_mode=feed_mode,
        ),
        is_commercial=False,
        created_at=datetime(2026, 11, 20, 8, 0, tzinfo=UTC),
    )


class ProfileRepositoryFake:
    """In-memory profile part of `AccountRepository`: one table of app profiles."""

    def __init__(self, *profiles: AppProfile) -> None:
        self.profiles = {profile.user_id: profile for profile in profiles}
        self.locked: list[UUID] = []
        self.profile_writes: list[ProfileChange] = []
        self.commercial_writes: list[CommercialChange] = []

    async def get_profile(self, user_id: UUID) -> AppProfile | None:
        return self.profiles.get(user_id)

    async def lock_profile(self, user_id: UUID) -> AppProfile | None:
        self.locked.append(user_id)
        return self.profiles.get(user_id)

    async def update_profile(self, user_id: UUID, change: ProfileChange, now: datetime) -> None:
        self.profile_writes.append(change)

    async def update_commercial(
        self, user_id: UUID, change: CommercialChange, now: datetime
    ) -> None:
        self.commercial_writes.append(change)


SYNTHETIC_CITY_ID = UUID("2a28dc09-fb56-53ec-ad97-5bca5d84256a")


def make_app_profile(
    *,
    role: UserRole = UserRole.USER,
    status: UserStatus = UserStatus.ACTIVE,
    display_name: str | None = "Synthetic Person",
    interest_ids: tuple[UUID, ...] = (),
    is_commercial: bool = False,
    commercial_set_by: CommercialSetBy | None = None,
    gender: Gender | None = None,
    avatar_media_id: UUID | None = None,
    created_at: datetime = datetime(2026, 1, 10, 8, 0, tzinfo=UTC),
) -> AppProfile:
    return AppProfile(
        user_id=uuid4(),
        role=role,
        status=status,
        display_name=display_name,
        gender=gender,
        city_id=SYNTHETIC_CITY_ID,
        interest_ids=interest_ids,
        spoken_languages=(SpokenLanguage.RU, SpokenLanguage.EN),
        avatar_media_id=avatar_media_id,
        cover_media_id=None,
        is_commercial=is_commercial,
        commercial_set_by=commercial_set_by,
        created_at=created_at,
    )


class CatalogReaderFake:
    """Knows the synthetic city and the given active interests; names follow the language."""

    def __init__(self, *interest_ids: UUID, inactive: Collection[UUID] = ()) -> None:
        self.interest_ids = set(interest_ids)
        self.inactive = set(inactive)

    async def get_cities(self, ids: Sequence[UUID], language: str) -> dict[UUID, CatalogItemValue]:
        return {
            city_id: CatalogItemValue(
                id=city_id, name=f"Almaty-{language}", slug="almaty", is_active=True
            )
            for city_id in ids
            if city_id == SYNTHETIC_CITY_ID
        }

    async def get_categories(
        self, ids: Sequence[UUID], language: str
    ) -> dict[UUID, CatalogItemValue]:
        return {
            item_id: CatalogItemValue(
                id=item_id,
                name=f"interest-{language}",
                slug=str(item_id),
                is_active=item_id not in self.inactive,
            )
            for item_id in ids
            if item_id in self.interest_ids
        }


class PassScreening:
    async def screen(self, texts: Sequence[Any]) -> ScreeningResult:
        return ScreeningResult(verdict=ScreeningVerdict.PASS, matches=(), rule_code="P19")


class MediaReaderFake:
    def __init__(self, *images: MediaImageValue) -> None:
        self.images = {image.media_id: image for image in images}

    async def get_images(self, media_ids: Collection[UUID]) -> dict[UUID, MediaImageValue]:
        return {
            media_id: self.images[media_id] for media_id in media_ids if media_id in self.images
        }

    async def get_restricted_images(
        self, media_ids: Collection[UUID], ttl_seconds: int = 300
    ) -> dict[UUID, MediaImageValue]:
        raise AssertionError("not used by users profiles")


class OrganizerStatsFake:
    def __init__(self, stats: OrganizerEventStats | None = None, *, failing: bool = False) -> None:
        self.stats = stats or OrganizerEventStats(0, 0, 0, 0)
        self.failing = failing

    async def get_stats(self, user_ids: Sequence[UUID]) -> dict[UUID, OrganizerEventStats]:
        if self.failing:
            raise DependencyUnavailableError("events")
        return {user_id: self.stats for user_id in user_ids}


class AttendanceStatsFake:
    def __init__(self, stats: ProfileAttendanceStats | None = None) -> None:
        self.stats = stats or ProfileAttendanceStats(0, 0, 0, 0, None)

    async def get_profile_stats(
        self, user_ids: Sequence[UUID]
    ) -> dict[UUID, ProfileAttendanceStats]:
        return {user_id: self.stats for user_id in user_ids}


class ReliabilityReaderFake:
    def __init__(self, own: OwnReliability | None = None) -> None:
        self.own = own or OwnReliability(
            reliability_percent=None, counted_confirmations=0, attended=0, restriction=None
        )

    async def get_own_reliability(self, user_id: UUID) -> OwnReliability:
        return self.own

    async def get_restriction(self, restriction_id: UUID) -> Any:
        raise AssertionError("not used by users profiles")


class AutomatedDecisionReaderFake:
    def __init__(self, decision: AutomatedDecisionInfo | None = None) -> None:
        self.decision = decision
        self.calls: list[tuple[UUID, str, str]] = []

    async def get_active_decision(
        self, user_id: UUID, decision_type: str, language: str
    ) -> AutomatedDecisionInfo | None:
        self.calls.append((user_id, decision_type, language))
        return self.decision


class BlockReaderFake:
    def __init__(self, *pairs: tuple[UUID, UUID]) -> None:
        self.pairs = set(pairs)

    async def has_blocked(self, blocker_id: UUID, blocked_id: UUID) -> bool:
        return (blocker_id, blocked_id) in self.pairs


def make_profile_sources(
    *,
    catalogs: CatalogReaderFake | None = None,
    media: MediaReaderFake | None = None,
    organizer_stats: OrganizerStatsFake | None = None,
    attendance_stats: AttendanceStatsFake | None = None,
) -> ProfileSources:
    return ProfileSources(
        catalogs=cast(Any, catalogs or CatalogReaderFake()),
        media=cast(Any, media or MediaReaderFake()),
        organizer_stats=cast(Any, organizer_stats or OrganizerStatsFake()),
        attendance_stats=cast(Any, attendance_stats or AttendanceStatsFake()),
    )


class AccountDeletionRepositoryFake:
    """In-memory `AccountDeletionRepository`: one open deletion per user. With `accounts`, the
    erasure writes change that fake's users rows; `steps` records the order of the writes."""

    def __init__(self, accounts: AccountHoldRepositoryFake | None = None) -> None:
        self.deletions: list[AccountDeletion] = []
        self.dates: dict[UUID, tuple[datetime, date]] = {}
        self.accounts = accounts
        self.legal_holds: dict[UUID, list[LegalHold]] = {}
        self.locked_elsewhere: set[UUID] = set()
        self.cleared: list[UUID] = []
        self.finished: dict[
            UUID, tuple[DeletionStatus, tuple[HeldScope, ...], datetime | None]
        ] = {}
        self.steps: list[str] = []

    def add_sign_in_blocked(self, user_id: UUID, *, due_on: date) -> AccountDeletion:
        stored = AccountDeletion(
            id=uuid4(),
            user_id=user_id,
            source=DeletionSource.USER,
            reason=DeletionReason.USER_REQUEST,
            requested_at=datetime(2026, 11, 2, 9, 0, tzinfo=UTC),
            verified_at=datetime(2026, 11, 2, 9, 0, tzinfo=UTC),
            sign_in_blocked_at=datetime(2026, 11, 2, 9, 0, tzinfo=UTC),
            due_on=due_on,
            status=DeletionStatus.SIGN_IN_BLOCKED,
        )
        self.deletions.append(stored)
        return stored

    def status_of(self, deletion_id: UUID) -> DeletionStatus:
        return next(item.status for item in self.deletions if item.id == deletion_id)

    async def insert_deletion(
        self, user_id: UUID, deletion: NewAccountDeletion
    ) -> AccountDeletion | None:
        if any(
            existing.user_id == user_id and existing.status is not DeletionStatus.COMPLETED
            for existing in self.deletions
        ):
            return None
        stored = AccountDeletion(
            id=uuid4(),
            user_id=user_id,
            source=deletion.source,
            reason=deletion.reason,
            requested_at=deletion.requested_at,
            verified_at=deletion.requested_at,
            sign_in_blocked_at=deletion.requested_at,
            due_on=deletion.due_on,
            status=DeletionStatus.SIGN_IN_BLOCKED,
        )
        self.deletions.append(stored)
        return stored

    async def set_deletion_dates(
        self, user_id: UUID, *, requested_at: datetime, due_on: date, now: datetime
    ) -> None:
        self.dates[user_id] = (requested_at, due_on)

    async def list_sign_in_blocked(
        self, *, limit: int, after: AccountDeletion | None = None
    ) -> Sequence[AccountDeletion]:
        self.steps.append("list")
        pending = sorted(
            (item for item in self.deletions if item.status is DeletionStatus.SIGN_IN_BLOCKED),
            key=lambda item: (item.due_on, item.id),
        )
        if after is not None:
            pending = [
                item for item in pending if (item.due_on, item.id) > (after.due_on, after.id)
            ]
        return pending[:limit]

    async def lock_sign_in_blocked(self, deletion_id: UUID) -> AccountDeletion | None:
        if deletion_id in self.locked_elsewhere:
            return None
        return next(
            (
                item
                for item in self.deletions
                if item.id == deletion_id and item.status is DeletionStatus.SIGN_IN_BLOCKED
            ),
            None,
        )

    async def list_active_legal_holds(self, user_id: UUID) -> Sequence[LegalHold]:
        return list(self.legal_holds.get(user_id, []))

    async def set_deleted_at(self, user_id: UUID, deleted_at: datetime) -> None:
        self.steps.append("set_deleted_at")
        if self.accounts is not None:
            self.accounts.accounts[user_id] = replace(
                self.accounts.accounts[user_id], deleted_at=deleted_at
            )

    async def clear_personal_fields(self, user_id: UUID, now: datetime) -> None:
        self.steps.append("clear_personal_fields")
        if self.accounts is not None:
            # `ck_users_app_profile`: only a `deleted` app user may lose the profile fields.
            assert self.accounts.accounts[user_id].derived.status is UserStatus.DELETED
        self.cleared.append(user_id)

    async def finish_deletion(
        self,
        deletion_id: UUID,
        *,
        status: DeletionStatus,
        held_scopes: Sequence[HeldScope],
        completed_at: datetime | None,
    ) -> None:
        self.steps.append("finish_deletion")
        self.finished[deletion_id] = (status, tuple(held_scopes), completed_at)
        self.deletions = [
            replace(item, status=status) if item.id == deletion_id else item
            for item in self.deletions
        ]


class ConsentRepositoryFake:
    """In-memory `ConsentRepository`: append-only consent records and acknowledgments."""

    def __init__(self, *records: ConsentRecord, active_user_ids: Collection[UUID] = ()) -> None:
        self.records: list[ConsentRecord] = list(records)
        self.acknowledgments: dict[tuple[UUID, AcknowledgmentType, str], Acknowledgment] = {}
        self.acknowledgment_inserts = 0
        self.seen: list[UUID] = []
        self.active_user_ids = set(active_user_ids)

    def latest(self, user_id: UUID, consent_type: ConsentType) -> ConsentRecord | None:
        """The latest by `recorded_at`; of equal times the one appended last."""
        latest: ConsentRecord | None = None
        for record in self.records:
            if (
                record.user_id == user_id
                and record.consent_type is consent_type
                and (latest is None or record.recorded_at >= latest.recorded_at)
            ):
                latest = record
        return latest

    def of(self, user_id: UUID) -> list[ConsentRecord]:
        return [record for record in self.records if record.user_id == user_id]

    async def get_latest_consent_records(
        self, user_id: UUID
    ) -> Mapping[ConsentType, ConsentRecord]:
        latest = {consent_type: self.latest(user_id, consent_type) for consent_type in ConsentType}
        return {key: record for key, record in latest.items() if record is not None}

    async def insert_consent_record(
        self, user_id: UUID, record: NewConsentRecord, now: datetime
    ) -> ConsentRecord:
        stored = ConsentRecord(
            id=uuid4(),
            user_id=user_id,
            consent_type=record.consent_type,
            granted=record.granted,
            documents=record.documents,
            method=record.method,
            recorded_at=now,
        )
        self.records.append(stored)
        return stored

    async def insert_consent_record_if_latest(
        self, latest: ConsentRecord, record: NewConsentRecord, now: datetime
    ) -> ConsentRecord | None:
        current = self.latest(latest.user_id, latest.consent_type)
        if current is None or current.id != latest.id:
            return None
        return await self.insert_consent_record(latest.user_id, record, now)

    async def mark_reset_notice_seen(self, record_id: UUID, now: datetime) -> None:
        self.seen.append(record_id)
        self.records = [
            replace(record, reset_notice_seen_at=now)
            if record.id == record_id
            and record.consent_type is ConsentType.C5
            and record.method is ConsentMethod.TEXT_CHANGED
            and record.reset_notice_seen_at is None
            else record
            for record in self.records
        ]

    def _granted_c5_user_ids(self) -> list[UUID]:
        user_ids = sorted({record.user_id for record in self.records})
        return [
            user_id
            for user_id in user_ids
            if (latest := self.latest(user_id, ConsentType.C5)) is not None and latest.granted
        ]

    async def list_latest_granted_c5_records(
        self, after_user_id: UUID | None, limit: int
    ) -> Sequence[ConsentRecord]:
        user_ids = [
            user_id
            for user_id in self._granted_c5_user_ids()
            if after_user_id is None or user_id > after_user_id
        ][:limit]
        return [cast(ConsentRecord, self.latest(user_id, ConsentType.C5)) for user_id in user_ids]

    async def get_marketing_consents(self, user_ids: Collection[UUID]) -> Mapping[UUID, bool]:
        granted = set(self._granted_c5_user_ids())
        return {user_id: user_id in granted for user_id in user_ids}

    async def list_marketing_consenting_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        user_ids = [
            user_id for user_id in self._granted_c5_user_ids() if user_id in self.active_user_ids
        ]
        return user_ids[offset : offset + limit]

    async def get_latest_acknowledgments(
        self, user_id: UUID
    ) -> Mapping[AcknowledgmentType, Acknowledgment]:
        latest: dict[AcknowledgmentType, Acknowledgment] = {}
        for (owner, _, _), acknowledgment in self.acknowledgments.items():
            current = latest.get(acknowledgment.type)
            if owner == user_id and (
                current is None or acknowledgment.accepted_at >= current.accepted_at
            ):
                latest[acknowledgment.type] = acknowledgment
        return latest

    async def list_consent_records(self, user_id: UUID) -> Sequence[ConsentRecord]:
        return sorted(self.of(user_id), key=lambda record: record.recorded_at)

    async def list_acknowledgments(self, user_id: UUID) -> Sequence[Acknowledgment]:
        return sorted(
            (item for (owner, _, _), item in self.acknowledgments.items() if owner == user_id),
            key=lambda item: item.accepted_at,
        )

    async def insert_or_get_acknowledgment(
        self, user_id: UUID, acknowledgment: NewAcknowledgment, now: datetime
    ) -> Acknowledgment:
        key = (user_id, acknowledgment.type, acknowledgment.documents_key)
        if key not in self.acknowledgments:
            self.acknowledgment_inserts += 1
            self.acknowledgments[key] = Acknowledgment(
                type=acknowledgment.type, documents=acknowledgment.documents, accepted_at=now
            )
        return self.acknowledgments[key]


class LegalDocumentsFake:
    """`LegalDocumentVersionReader` with current versions per type (default `1.0`) and
    re-consent baselines; a version is current only when it equals the current one."""

    def __init__(
        self,
        current: Mapping[str, str] | None = None,
        baselines: Mapping[str, str] | None = None,
    ) -> None:
        self._current = dict(current or {})
        self._baselines = dict(baselines or {})

    def version(self, document_type: str) -> str:
        return self._current.get(document_type, "1.0")

    async def get_current_version(
        self, document_type: LegalDocumentType, language: str = "ru"
    ) -> LegalDocumentVersion:
        return (await self.get_current_versions([document_type], language))[document_type]

    async def get_current_versions(
        self, document_types: Collection[LegalDocumentType], language: str
    ) -> Mapping[str, LegalDocumentVersion]:
        return {
            document_type: LegalDocumentVersion(
                document_id=uuid5(NAMESPACE_URL, f"{document_type}:{self.version(document_type)}"),
                document_type=document_type,
                version=self.version(document_type),
                effective_at=datetime(2026, 11, 1, tzinfo=UTC),
                requires_reconsent=document_type in self._baselines,
                title=f"{document_type} ({language})",
            )
            for document_type in document_types
        }

    async def get_reconsent_baselines(
        self, document_types: Collection[LegalDocumentType]
    ) -> Mapping[str, str]:
        return {key: value for key, value in self._baselines.items() if key in document_types}

    async def is_current(self, document_type: LegalDocumentType, version: str) -> bool:
        return version == self.version(document_type)


def make_data_export(
    *,
    user_id: UUID | None = None,
    status: DataExportStatus = DataExportStatus.PREPARING,
    requested_at: datetime = datetime(2026, 11, 27, 12, 0, tzinfo=UTC),
    ready_at: datetime | None = None,
    link_expires_at: datetime | None = None,
    object_key: str | None = None,
    size_bytes: int | None = None,
    attempts: int = 0,
) -> DataExport:
    return DataExport(
        id=uuid4(),
        user_id=user_id or uuid4(),
        source=DataExportSource.USER,
        status=status,
        requested_at=requested_at,
        due_on=date(2026, 12, 18),
        ready_at=ready_at,
        link_expires_at=link_expires_at,
        object_key=object_key,
        size_bytes=size_bytes,
        attempts=attempts,
    )


def make_exported_account(
    user_id: UUID | None = None, *, is_deleted: bool = False
) -> ExportedAccount:
    return ExportedAccount(
        user_id=user_id or uuid4(),
        display_name="Synthetic Person",
        date_of_birth=date(1990, 1, 1),
        gender=Gender.FEMALE,
        city_id=uuid5(NAMESPACE_URL, "tests:city"),
        interest_ids=(uuid5(NAMESPACE_URL, "tests:interest"),),
        spoken_languages=(SpokenLanguage.RU, SpokenLanguage.KK),
        is_commercial=True,
        commercial_set_by=CommercialSetBy.USER,
        created_at=datetime(2026, 1, 15, 9, 30, tzinfo=UTC),
        settings=AccountSettings(
            interface_language=InterfaceLanguage.SYSTEM,
            effective_language=UserLanguage.KK,
            feed_mode=FeedMode.NON_PERSONALIZED,
        ),
        is_deleted=is_deleted,
    )


class DataExportRepositoryFake:
    """In-memory `DataExportRepository`."""

    def __init__(self, *exports: DataExport, accounts: Sequence[ExportedAccount] = ()) -> None:
        self.exports: dict[UUID, DataExport] = {export.id: export for export in exports}
        self.accounts = {account.user_id: account for account in accounts}
        self.locked_users: list[UUID] = []
        self.locked: list[UUID] = []

    async def lock_user_exports(self, user_id: UUID) -> None:
        self.locked_users.append(user_id)

    async def get_latest(self, user_id: UUID) -> DataExport | None:
        own = [export for export in self.exports.values() if export.user_id == user_id]
        return max(own, key=lambda export: export.requested_at, default=None)

    async def insert(self, user_id: UUID, export: NewDataExport) -> DataExport:
        stored = DataExport(
            id=uuid4(),
            user_id=user_id,
            source=export.source,
            status=DataExportStatus.PREPARING,
            requested_at=export.requested_at,
            due_on=export.due_on,
            ready_at=None,
            link_expires_at=None,
            object_key=None,
            size_bytes=None,
            attempts=0,
        )
        self.exports[stored.id] = stored
        return stored

    async def get(self, export_id: UUID) -> DataExport | None:
        return self.exports.get(export_id)

    async def lock(self, export_id: UUID) -> DataExport | None:
        self.locked.append(export_id)
        return self.exports.get(export_id)

    async def bump_attempts(self, export_id: UUID) -> int:
        export = self.exports[export_id]
        self.exports[export_id] = replace(export, attempts=export.attempts + 1)
        return export.attempts + 1

    async def mark_ready(self, export_id: UUID, file: DataExportFile) -> None:
        self.exports[export_id] = replace(
            self.exports[export_id],
            status=DataExportStatus.READY,
            ready_at=file.ready_at,
            link_expires_at=file.link_expires_at,
            object_key=file.object_key,
            size_bytes=file.size_bytes,
        )

    async def lock_link_expired(
        self, now: datetime, *, limit: int, after: DataExport | None = None
    ) -> Sequence[DataExport]:
        due = [
            export
            for export in self.exports.values()
            if export.status is DataExportStatus.READY
            and export.link_expires_at is not None
            and export.link_expires_at <= now
        ]
        due.sort(key=lambda export: (cast(datetime, export.link_expires_at), export.id))
        if after is not None:
            position = (cast(datetime, after.link_expires_at), after.id)
            due = [
                export
                for export in due
                if (cast(datetime, export.link_expires_at), export.id) > position
            ]
        return due[:limit]

    async def mark_expired(self, export_id: UUID) -> None:
        self.exports[export_id] = replace(
            self.exports[export_id], status=DataExportStatus.EXPIRED, object_key=None
        )

    async def get_exported_account(self, user_id: UUID) -> ExportedAccount | None:
        return self.accounts.get(user_id)


class DataExportStorageFake:
    """In-memory export store. `failures` store calls fail first, as a store that is down."""

    def __init__(self, *, failures: int = 0, failing_keys: Collection[str] = ()) -> None:
        self.opened = 0
        self.failing_keys = set(failing_keys)
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.deleted: list[str] = []
        self.presigned: list[tuple[str, int]] = []
        self.failures = failures

    @asynccontextmanager
    async def open(self) -> AsyncIterator[DataExportStorageFake]:
        self.opened += 1
        yield self

    def _fail_if_down(self) -> None:
        if self.failures > 0:
            self.failures -= 1
            raise DependencyUnavailableError("s3")

    async def put_object(self, key: str, body: bytes, content_type: str) -> None:
        self._fail_if_down()
        self.objects[key] = (body, content_type)

    async def delete_object(self, key: str) -> None:
        self._fail_if_down()
        if key in self.failing_keys:
            raise DependencyUnavailableError("s3")
        self.deleted.append(key)
        self.objects.pop(key, None)

    async def presign_get(self, key: str, *, expires_in_seconds: int) -> tuple[str, datetime]:
        self.presigned.append((key, expires_in_seconds))
        return (
            f"https://store.example.test/{key}?signature=synthetic",
            datetime(2026, 11, 27, 12, 5, tzinfo=UTC),
        )
