"""In-memory doubles for the event and join reaction tests (story 20-8): the real creation
pipeline runs over fake repositories and readers, so a subscriber test checks the rows it makes."""

import asyncio
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import NotificationProfile
from app.common.contracts.event_facts import EventFacts
from app.common.events.envelope import EventEnvelope
from app.common.events.jobs import JobRequest
from app.common.events.subscriber import Subscriber
from app.core.dependencies import build_event_registry, build_notification_deps
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.domain.entities import MergeCandidate, NewNotification
from app.modules.notifications.domain.enums import NotificationType as T

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
SESSION = cast(AsyncSession, object())


@dataclass
class StoredRow:
    notification: NewNotification
    params: dict[str, Any]
    created_at: datetime
    read_at: datetime | None = None


class Notifications:
    def __init__(self) -> None:
        self.rows: dict[UUID, StoredRow] = {}

    async def insert(self, notification: NewNotification) -> bool:
        if any(
            row.notification.source_outbox_id == notification.source_outbox_id
            and row.notification.user_id == notification.user_id
            for row in self.rows.values()
        ):
            return False
        self.rows[notification.id] = StoredRow(
            notification, dict(notification.params), notification.created_at
        )
        return True

    async def lock_merge_candidate(
        self, user_id: UUID, merge_key: str, now: datetime
    ) -> MergeCandidate | None:
        for notification_id, row in self.rows.items():
            stored = row.notification
            if (
                stored.user_id == user_id
                and stored.merge_key == merge_key
                and stored.merge_window_ends_at is not None
                and stored.merge_window_ends_at > now
            ):
                return MergeCandidate(id=notification_id, params=row.params)
        return None

    async def apply_merge(self, notification_id: UUID, **values: Any) -> None:
        row = self.rows[notification_id]
        row.params = values["params"]
        row.created_at = values["now"]
        row.read_at = None

    def of(self, user_id: UUID) -> list[StoredRow]:
        return [row for row in self.rows.values() if row.notification.user_id == user_id]


class Settings:
    def __init__(self, disabled: Mapping[T, set[UUID]] | None = None) -> None:
        self._disabled = disabled or {}

    async def list_disabled_user_ids(
        self, user_ids: Collection[UUID], notification_type: T
    ) -> frozenset[UUID]:
        return frozenset(set(user_ids) & self._disabled.get(notification_type, set()))


class Accounts:
    """Every user is active unless listed as another status; `erased` users are tombstoned."""

    def __init__(
        self,
        statuses: Mapping[UUID, str] | None = None,
        erased: Collection[UUID] = (),
    ) -> None:
        self._statuses = statuses or {}
        self._erased = frozenset(erased)

    async def get_notification_profiles(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, NotificationProfile]:
        return {
            user_id: NotificationProfile(
                user_id=user_id,
                status=cast(Any, self._statuses.get(user_id, "active")),
                language="ru",
                city_id=None,
                category_ids=(),
                non_personalized_feed=False,
            )
            for user_id in user_ids
        }

    async def filter_erased(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        return frozenset(set(user_ids) & self._erased)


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


class Events:
    """An `EventReader` that knows the given events only."""

    def __init__(self, *facts: EventFacts) -> None:
        self._facts = {item.event_id: item for item in facts}

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        return self._facts.get(event_id)


@dataclass
class ScheduleRow:
    organizer_id: UUID
    fire_at: datetime
    status: str = "scheduled"


@dataclass
class Schedules:
    rows: dict[UUID, ScheduleRow] = field(default_factory=dict)

    async def arm(
        self, event_id: UUID, *, organizer_id: UUID, fire_at: datetime, now: datetime
    ) -> None:
        row = self.rows.get(event_id)
        if row is None:
            self.rows[event_id] = ScheduleRow(organizer_id, fire_at)
        elif row.status in ("scheduled", "skipped"):
            self.rows[event_id] = ScheduleRow(organizer_id, fire_at, "scheduled")

    async def cancel(self, event_id: UUID, *, now: datetime) -> None:
        row = self.rows.get(event_id)
        if row is not None and row.status in ("scheduled", "skipped"):
            row.status = "cancelled"


def facts(
    event_id: UUID,
    *,
    title: str = "Board games",
    organizer_id: UUID | None = None,
    event_type: Literal["public", "private"] = "public",
) -> EventFacts:
    return EventFacts(
        event_id=event_id,
        organizer_id=organizer_id or uuid4(),
        type=event_type,
        state="published",
        title=title,
        category_id=uuid4(),
        city_id=uuid4(),
        start_at=NOW,
        end_at=NOW,
        capacity=10,
        join_policy="open",
        restriction=None,
        place_id=None,
        place_name=None,
        location_text="Abay 1",
        location_lat=0.0,
        location_lng=0.0,
        meeting_point_text=None,
        cover_media_id=None,
        cancelled_at=None,
        first_published_at=None,
        last_material_change_at=None,
        review_round=1,
    )


@dataclass
class World:
    notifications: Notifications = field(default_factory=Notifications)
    settings: Settings = field(default_factory=Settings)
    accounts: Accounts = field(default_factory=Accounts)
    outbox: Outbox = field(default_factory=Outbox)
    events: Events = field(default_factory=Events)
    schedules: Schedules = field(default_factory=Schedules)
    now: datetime = NOW

    def deps(self) -> NotificationDeps:
        return replace(
            build_notification_deps(build_event_registry()),
            notifications_for=lambda _session: cast(Any, self.notifications),
            settings_for=lambda _session: cast(Any, self.settings),
            accounts_for=lambda _session: cast(Any, self.accounts),
            blocks_for=lambda _session: cast(Any, Blocks()),
            outbox_for=lambda _session: cast(Any, self.outbox),
            events_for=lambda _session: cast(Any, self.events),
            check_off_schedules_for=lambda _session: cast(Any, self.schedules),
            clock=lambda: self.now,
        )

    def deliver(
        self,
        subscribers: tuple[Subscriber, ...],
        subscriber_name: str,
        payload: Mapping[str, Any],
        *,
        outbox_id: UUID | None = None,
    ) -> UUID:
        """Runs one subscriber's effect on a payload; returns the envelope's outbox id."""
        subscriber = next(item for item in subscribers if item.name == subscriber_name)
        envelope_id = outbox_id or uuid4()
        asyncio.run(
            subscriber.handle(
                EventEnvelope(
                    outbox_id=envelope_id,
                    name=subscriber.event_name,
                    version=subscriber.event_version,
                    occurred_at=self.now,
                    aggregate_type=subscriber.event_name.split(".")[1],
                    aggregate_id=uuid4(),
                    aggregate_seq=1,
                    payload=dict(payload),
                ),
                SESSION,
            )
        )
        return envelope_id
