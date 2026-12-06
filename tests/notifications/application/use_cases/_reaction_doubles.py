"""In-memory doubles for the invitation, chat and reminder reactions (story 20-9). They carry the
filters of the real pipeline inputs (account status, erasure, switched-off types, blocks)."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from app.common.contracts.accounts import AccountReader, AccountStatus, NotificationProfile
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.notifications.application.dto import NotificationCreation
from app.modules.notifications.domain.entities import (
    MergeCandidate,
    NewNotification,
)
from app.modules.notifications.domain.enums import NotificationType
from app.modules.notifications.domain.interfaces.repositories import (
    NotificationRepository,
    SettingRepository,
)

NOON = datetime(2026, 12, 7, 7, 0, tzinfo=UTC)  # 12:00 Asia/Almaty
NIGHT = datetime(2026, 12, 7, 18, 30, tzinfo=UTC)  # 23:30 Asia/Almaty


class Notifications:
    def __init__(self) -> None:
        self.rows: dict[UUID, NewNotification] = {}
        self.read: dict[UUID, datetime] = {}
        self.chat_read_calls: list[tuple[UUID, UUID]] = []

    async def insert(self, notification: NewNotification) -> bool:
        if any(
            row.source_outbox_id == notification.source_outbox_id
            and row.user_id == notification.user_id
            for row in self.rows.values()
        ):
            return False
        self.rows[notification.id] = notification
        return True

    async def lock_merge_candidate(
        self, user_id: UUID, merge_key: str, now: datetime
    ) -> MergeCandidate | None:
        return None

    async def mark_chat_read(self, user_id: UUID, chat_id: UUID, *, now: datetime) -> int:
        self.chat_read_calls.append((user_id, chat_id))
        marked = 0
        for notification in self.rows.values():
            if (
                notification.user_id == user_id
                and notification.type is NotificationType.CHAT_MESSAGE
                and notification.target.chat_id == chat_id
                and notification.id not in self.read
            ):
                self.read[notification.id] = now
                marked += 1
        return marked

    def of_user(self, user_id: UUID) -> list[NewNotification]:
        return [row for row in self.rows.values() if row.user_id == user_id]


class Settings:
    def __init__(self, disabled: Mapping[NotificationType, set[UUID]] | None = None) -> None:
        self._disabled = disabled or {}

    async def list_disabled_user_ids(
        self, user_ids: Collection[UUID], notification_type: NotificationType
    ) -> frozenset[UUID]:
        return frozenset(set(user_ids) & self._disabled.get(notification_type, set()))


class Accounts:
    def __init__(
        self,
        statuses: Mapping[UUID, AccountStatus],
        erased: Collection[UUID] = (),
    ) -> None:
        self._statuses = statuses
        self._erased = frozenset(erased)

    async def get_notification_profiles(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, NotificationProfile]:
        return {
            user_id: NotificationProfile(
                user_id=user_id,
                status=self._statuses[user_id],
                language="ru",
                city_id=None,
                category_ids=(),
                non_personalized_feed=False,
            )
            for user_id in user_ids
            if user_id in self._statuses
        }

    async def filter_erased(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        return frozenset(set(user_ids) & self._erased)


class Blocks:
    def __init__(self, pairs: Collection[tuple[UUID, UUID]] = ()) -> None:
        self._pairs = frozenset(pairs)

    async def has_blocked_batch(
        self, pairs: Collection[tuple[UUID, UUID]]
    ) -> frozenset[tuple[UUID, UUID]]:
        return frozenset(set(pairs) & self._pairs)


class Outbox:
    def __init__(self) -> None:
        self.jobs: list[JobRequest] = []

    async def request_job(self, request: JobRequest) -> UUID:
        self.jobs.append(request)
        return uuid4()


@dataclass
class Events:
    facts: dict[UUID, EventFacts] = field(default_factory=dict)

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        return self.facts.get(event_id)


def event_facts(
    event_id: UUID,
    *,
    kind: Literal["public", "private"] = "public",
    title: str = "Board games",
    **changes: Any,
) -> EventFacts:
    values: dict[str, Any] = {
        "event_id": event_id,
        "organizer_id": uuid4(),
        "type": kind,
        "state": "published",
        "title": title,
        "category_id": uuid4(),
        "city_id": uuid4(),
        "start_at": datetime(2026, 12, 8, 13, 0, tzinfo=UTC),
        "end_at": datetime(2026, 12, 8, 16, 0, tzinfo=UTC),
        "capacity": 10,
        "join_policy": "open",
        "restriction": None,
        "place_id": uuid4(),
        "place_name": "Cafe Ular",
        "location_text": "Abay 1, Almaty",
        "location_lat": 43.2,
        "location_lng": 76.9,
        "meeting_point_text": "By the red door",
        "cover_media_id": None,
        "cancelled_at": None,
        "first_published_at": None,
        "last_material_change_at": None,
        "review_round": 0,
    }
    values.update(changes)
    return EventFacts(**values)


def creation(
    *,
    users: Collection[UUID],
    notifications: Notifications,
    outbox: Outbox,
    now: datetime = NOON,
    disabled: Mapping[NotificationType, set[UUID]] | None = None,
    blocked: Collection[tuple[UUID, UUID]] = (),
    erased: Collection[UUID] = (),
    statuses: Mapping[UUID, AccountStatus] | None = None,
) -> NotificationCreation:
    return NotificationCreation(
        cast(NotificationRepository, notifications),
        cast(SettingRepository, Settings(disabled)),
        cast(AccountReader, Accounts(statuses or dict.fromkeys(users, "active"), erased)),
        cast(BlockReader, Blocks(blocked)),
        cast(EventOutbox, outbox),
        lambda: now,
    )


def events_reader(events: Events) -> EventReader:
    return cast(EventReader, events)
