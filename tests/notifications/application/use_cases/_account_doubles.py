"""In-memory doubles of the creation pipeline's ports for the story 20-7 account reactions."""

from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader, AccountStatus, NotificationProfile
from app.common.contracts.blocks import BlockReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.notifications.domain.entities import DeviceToken, NewNotification
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationType,
    PushPermission,
)
from app.modules.notifications.domain.interfaces.repositories import (
    DeliveryRepository,
    NotificationRepository,
    PushTokenRepository,
    SettingRepository,
)

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


class Notifications:
    def __init__(self) -> None:
        self.rows: dict[UUID, NewNotification] = {}
        self.schedules: dict[UUID, UUID] = {}

    async def insert(self, notification: NewNotification) -> bool:
        if any(
            row.source_outbox_id == notification.source_outbox_id
            and row.user_id == notification.user_id
            for row in self.rows.values()
        ):
            return False
        self.rows[notification.id] = notification
        return True

    async def delete_for_user(self, user_id: UUID) -> int:
        gone = [key for key, row in self.rows.items() if row.user_id == user_id]
        for key in gone:
            del self.rows[key]
        return len(gone)

    async def delete_for_user_by_status(
        self,
        user_id: UUID,
        types: Collection[NotificationType],
        statuses: Collection[DeliveryStatus],
    ) -> int:
        gone = [
            key
            for key, row in self.rows.items()
            if row.user_id == user_id and row.type in types and row.delivery_status in statuses
        ]
        for key in gone:
            del self.rows[key]
        return len(gone)

    async def delete_check_off_schedules(self, organizer_id: UUID) -> int:
        gone = [key for key, owner in self.schedules.items() if owner == organizer_id]
        for key in gone:
            del self.schedules[key]
        return len(gone)


class Deliveries:
    def __init__(self) -> None:
        self.abandoned: list[tuple[UUID, frozenset[NotificationType]]] = []

    async def abandon_failed_for_user(
        self, user_id: UUID, types: Collection[NotificationType]
    ) -> int:
        self.abandoned.append((user_id, frozenset(types)))
        return 0


class Settings:
    def __init__(self, switches: Mapping[UUID, int] | None = None) -> None:
        self.switches = dict(switches or {})

    async def list_disabled_user_ids(
        self, user_ids: Collection[UUID], notification_type: NotificationType
    ) -> frozenset[UUID]:
        return frozenset()

    async def delete_for_user(self, user_id: UUID) -> int:
        return self.switches.pop(user_id, 0)


class Tokens:
    def __init__(self, sessions: Mapping[UUID, UUID] | None = None) -> None:
        self.sessions = dict(sessions or {})  # session id -> user id

    async def list_devices(self, user_id: UUID) -> list[DeviceToken]:
        return [
            DeviceToken(
                id=uuid4(),
                token_ciphertext=b"",
                language="ru",
                permission=PushPermission.GRANTED,
                session_id=session_id,
            )
            for session_id, owner in self.sessions.items()
            if owner == user_id
        ]

    async def delete_for_session(self, session_id: UUID) -> bool:
        return self.sessions.pop(session_id, None) is not None

    async def delete_for_user(self, user_id: UUID) -> int:
        gone = [key for key, owner in self.sessions.items() if owner == user_id]
        for key in gone:
            del self.sessions[key]
        return len(gone)


class Accounts:
    def __init__(
        self, statuses: Mapping[UUID, AccountStatus] | None = None, erased: Collection[UUID] = ()
    ) -> None:
        self.statuses = dict(statuses or {})
        self.erased = frozenset(erased)

    async def get_notification_profiles(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, NotificationProfile]:
        return {
            user_id: NotificationProfile(
                user_id=user_id,
                status=self.statuses.get(user_id, "active"),
                language="ru",
                city_id=None,
                category_ids=(),
                non_personalized_feed=False,
            )
            for user_id in user_ids
        }

    async def filter_erased(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        return frozenset(set(user_ids) & self.erased)


class Blocks:
    async def has_blocked_batch(
        self, pairs: Collection[tuple[UUID, UUID]]
    ) -> frozenset[tuple[UUID, UUID]]:
        return frozenset()


class Outbox:
    def __init__(self) -> None:
        self.jobs: list[JobRequest] = []

    async def request_job(self, request: JobRequest) -> UUID:
        self.jobs.append(request)
        return uuid4()


class Pipeline:
    """One set of doubles; `ports()` gives the arguments of the use cases in their order."""

    def __init__(
        self,
        *,
        accounts: Accounts | None = None,
        tokens: Tokens | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.notifications = Notifications()
        self.deliveries = Deliveries()
        self.settings = settings or Settings()
        self.tokens = tokens or Tokens()
        self.accounts = accounts or Accounts()
        self.outbox = Outbox()

    def creation(
        self,
    ) -> tuple[
        NotificationRepository, SettingRepository, AccountReader, BlockReader, EventOutbox, Clock
    ]:
        return (
            cast(NotificationRepository, self.notifications),
            cast(SettingRepository, self.settings),
            cast(AccountReader, self.accounts),
            cast(BlockReader, Blocks()),
            cast(EventOutbox, self.outbox),
            lambda: NOW,
        )

    def delivery_repository(self) -> DeliveryRepository:
        return cast(DeliveryRepository, self.deliveries)

    def push_tokens(self) -> PushTokenRepository:
        return cast(PushTokenRepository, self.tokens)

    def deps_overrides(self) -> dict[str, Any]:
        """`NotificationDeps` fields that point the subscribers at these doubles."""
        return {
            "notifications_for": lambda _session: self.notifications,
            "deliveries_for": lambda _session: self.deliveries,
            "settings_for": lambda _session: self.settings,
            "push_tokens_for": lambda _session: self.tokens,
            "accounts_for": lambda _session: self.accounts,
            "blocks_for": lambda _session: Blocks(),
            "outbox_for": lambda _session: self.outbox,
            "clock": lambda: NOW,
        }
