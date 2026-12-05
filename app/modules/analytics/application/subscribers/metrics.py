"""Metric subscribers of analytics (analytics.md §6.2; story 22-4). The composition root builds
them with `metrics_subscribers()` and lists them in `build_subscribers()`. Delivery is
deduplicated by the platform inbox; the clock is read once per delivery. Participant user ids in
the attendances payloads are counted and dropped: never stored, never logged."""

from collections.abc import Callable
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.attendances_events import (
    EVENT_EVALUATED,
    EVENT_EVALUATED_VERSION,
    RECORDING_CORRECTED,
    RECORDING_CORRECTED_VERSION,
)
from app.common.contracts.event_facts import EventReader
from app.common.contracts.events_events import EVENT_CANCELLED, EVENT_CANCELLED_VERSION
from app.common.contracts.participations_events import (
    EVENT_START_SNAPSHOTTED,
    EVENT_START_SNAPSHOTTED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.analytics.application.use_cases.apply_start_snapshot import (
    ApplyStartSnapshotUseCase,
)
from app.modules.analytics.application.use_cases.drop_event_metrics import (
    DropEventMetricsUseCase,
)
from app.modules.analytics.application.use_cases.upsert_event_metrics import (
    UpsertEventMetricsUseCase,
)
from app.modules.analytics.domain.enums import MetricRecordingStatus
from app.modules.analytics.domain.interfaces.repositories import (
    EventMetricRepository,
    WeeklyMetricRepository,
)

UPSERT_ON_EVALUATED_SUBSCRIBER: Final = "analytics.upsert_metrics_on_evaluated"
UPSERT_ON_CORRECTED_SUBSCRIBER: Final = "analytics.upsert_metrics_on_corrected"
APPLY_START_SNAPSHOT_SUBSCRIBER: Final = "analytics.apply_start_snapshot"
DROP_ON_CANCELLED_SUBSCRIBER: Final = "analytics.drop_metrics_on_cancelled"

EventMetricsFor = Callable[[AsyncSession], EventMetricRepository]
WeeklyMetricsFor = Callable[[AsyncSession], WeeklyMetricRepository]
EventsFor = Callable[[AsyncSession], EventReader]


def _uuid(value: Any) -> UUID:
    return UUID(str(value))


def _time(value: Any) -> datetime:
    return datetime.fromisoformat(str(value))


class _UpsertMetricsSubscriber(Subscriber):
    """Evaluated and corrected carry the same fields (`_events.md`); corrected reaches closed
    weeks too (BRQ-06 A8)."""

    def __init__(
        self,
        name: str,
        event_name: str,
        event_version: int,
        event_metrics_for: EventMetricsFor,
        weekly_metrics_for: WeeklyMetricsFor,
        events_for: EventsFor,
        clock: Clock,
    ) -> None:
        self.name = name
        self.event_name = event_name
        self.event_version = event_version
        self._event_metrics_for = event_metrics_for
        self._weekly_metrics_for = weekly_metrics_for
        self._events_for = events_for
        self._clock = clock

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await UpsertEventMetricsUseCase(
            self._event_metrics_for(session),
            self._weekly_metrics_for(session),
            self._events_for(session),
        ).execute(
            event_id=_uuid(payload["event_id"]),
            organizer_id=_uuid(payload["organizer_id"]),
            start_at=_time(payload["start_at"]),
            recording_status=MetricRecordingStatus(str(payload["recording_status"])),
            participant_user_ids=[_uuid(item) for item in payload["participant_user_ids"]],
            confirmations_count=int(payload["confirmations_count"]),
            is_correction=self.event_name == RECORDING_CORRECTED,
            now=self._clock(),
        )


class _ApplyStartSnapshotSubscriber(Subscriber):
    name = APPLY_START_SNAPSHOT_SUBSCRIBER
    event_name = EVENT_START_SNAPSHOTTED
    event_version = EVENT_START_SNAPSHOTTED_VERSION

    def __init__(
        self,
        event_metrics_for: EventMetricsFor,
        weekly_metrics_for: WeeklyMetricsFor,
        events_for: EventsFor,
        clock: Clock,
    ) -> None:
        self._event_metrics_for = event_metrics_for
        self._weekly_metrics_for = weekly_metrics_for
        self._events_for = events_for
        self._clock = clock

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await ApplyStartSnapshotUseCase(
            self._event_metrics_for(session),
            self._weekly_metrics_for(session),
            self._events_for(session),
        ).execute(
            event_id=_uuid(payload["event_id"]),
            going_count=int(payload["going_count"]),
            capacity=int(payload["capacity"]),
            now=self._clock(),
        )


class _DropMetricsOnCancelledSubscriber(Subscriber):
    name = DROP_ON_CANCELLED_SUBSCRIBER
    event_name = EVENT_CANCELLED
    event_version = EVENT_CANCELLED_VERSION

    def __init__(
        self,
        event_metrics_for: EventMetricsFor,
        weekly_metrics_for: WeeklyMetricsFor,
        clock: Clock,
    ) -> None:
        self._event_metrics_for = event_metrics_for
        self._weekly_metrics_for = weekly_metrics_for
        self._clock = clock

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await DropEventMetricsUseCase(
            self._event_metrics_for(session), self._weekly_metrics_for(session)
        ).execute(event_id=_uuid(event.payload["event_id"]), now=self._clock())


def metrics_subscribers(
    event_metrics_for: EventMetricsFor,
    weekly_metrics_for: WeeklyMetricsFor,
    events_for: EventsFor,
    clock: Clock = utc_now,
) -> tuple[Subscriber, ...]:
    return (
        _UpsertMetricsSubscriber(
            UPSERT_ON_EVALUATED_SUBSCRIBER,
            EVENT_EVALUATED,
            EVENT_EVALUATED_VERSION,
            event_metrics_for,
            weekly_metrics_for,
            events_for,
            clock,
        ),
        _UpsertMetricsSubscriber(
            UPSERT_ON_CORRECTED_SUBSCRIBER,
            RECORDING_CORRECTED,
            RECORDING_CORRECTED_VERSION,
            event_metrics_for,
            weekly_metrics_for,
            events_for,
            clock,
        ),
        _ApplyStartSnapshotSubscriber(event_metrics_for, weekly_metrics_for, events_for, clock),
        _DropMetricsOnCancelledSubscriber(event_metrics_for, weekly_metrics_for, clock),
    )
