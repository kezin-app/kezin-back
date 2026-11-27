"""In-memory doubles for users application tests."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import DomainEvent
from app.common.pagination.schemas import SortingMethod
from app.modules.users.domain.entities import (
    AccountHold,
    AccountSettings,
    Acknowledgment,
    AppAccount,
    ConsentRecord,
    DerivedAccountStatus,
    HoldRelease,
    LockedAccount,
    NewAccountHold,
    PhoneNumber,
    SettingsChange,
    User,
    UserPreferences,
    UserProfile,
)
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AcknowledgmentType,
    ConsentType,
    FeedMode,
    InterfaceLanguage,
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

    async def update_profile(
        self,
        *,
        user_id: UUID,
        full_name: str | None,
        phone_number: PhoneNumber | None,
        now: datetime,
    ) -> UserProfile | None:
        raise NotImplementedError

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

    async def emit(self, event: DomainEvent) -> object:
        self.events.append(event)
        return object()

    async def request_job(self, request: object) -> UUID:
        raise AssertionError("not used by users")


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
