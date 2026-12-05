"""Event and weekly metrics from the producers' events on PostgreSQL (story 22-4).

`start_snapshotted`, `evaluated` and `cancelled` are built by their producers' own builders
(participations, attendances, events), so a producer change breaks these tests;
`attendances.recording.corrected` has no producer builder yet and is emitted with the `_events.md`
payload. Everything goes through the outbox and a real worker into the analytics subscribers over
the real repositories; `EventReader` is a double."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.attendance_records import RecordingStatus
from app.common.events.envelope import DomainEvent
from app.core.dependencies import build_event_registry
from app.modules.analytics.application.subscribers.metrics import metrics_subscribers
from app.modules.analytics.infrastructure.persistence.sqlalchemy_event_metric_repository import (
    SqlAlchemyEventMetricRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_weekly_metric_repository import (
    SqlAlchemyWeeklyMetricRepository,
)
from app.modules.attendances.domain.events import event_evaluated_event
from app.modules.events.domain.enums import EventState
from app.modules.events.domain.events import event_cancelled_event
from app.modules.participations.domain.events import event_start_snapshotted_event
from tests.analytics.fakes import START_AT, WEEK, FakeEventReader, make_event_facts
from tests.events.application.entity_support import event_entity
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 5, 9, 30, tzinfo=UTC)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


class _Metrics:
    def __init__(self, settings: Any) -> None:
        self.events = FakeEventReader()
        self.harness = OutboxHarness(
            settings,
            events=build_event_registry(),
            jobs=(),
            subscribers=metrics_subscribers(
                SqlAlchemyEventMetricRepository,
                SqlAlchemyWeeklyMetricRepository,
                lambda _session: self.events,
                lambda: NOW,
            ),
        )

    async def emit(self, event: DomainEvent) -> None:
        await self.harness.emit(
            event.aggregate_id, name=event.name, version=event.version, payload=event.payload
        )

    async def deliver(self, *events: DomainEvent) -> None:
        for event in events:
            await self.emit(event)
        await self.harness.run_until_idle()

    async def row(self, event_id: UUID) -> dict[str, Any] | None:
        rows = await self.harness.rows(
            "SELECT * FROM analytics_event_metrics WHERE event_id = :event_id", event_id=event_id
        )
        return None if not rows else dict(rows[0]._mapping)

    async def weeks(self) -> dict[Any, int]:
        rows = await self.harness.rows(
            "SELECT week_start, weekly_attended_participations FROM analytics_weekly_metrics"
        )
        return {row.week_start: row.weekly_attended_participations for row in rows}


def _evaluated(
    event_id: UUID,
    organizer_id: UUID,
    participants: int,
    confirmations: int,
    *,
    status: RecordingStatus = RecordingStatus.RECORDED,
) -> DomainEvent:
    return event_evaluated_event(
        event_id=event_id,
        organizer_id=organizer_id,
        start_at=START_AT,
        recording_status=status,
        participant_user_ids=[organizer_id, *(uuid4() for _ in range(participants))],
        confirmations_count=confirmations,
        evaluated_at=START_AT + timedelta(hours=26),
    )


def _corrected(
    event_id: UUID, organizer_id: UUID, start_at: datetime, participants: int, confirmations: int
) -> DomainEvent:
    return DomainEvent(
        name="attendances.recording.corrected",
        version=1,
        aggregate_id=event_id,
        payload={
            "event_id": event_id,
            "organizer_id": organizer_id,
            "start_at": start_at,
            "recording_status": "recorded",
            "participant_user_ids": [
                organizer_id,
                *(uuid4() for _ in range(participants)),
            ],
            "confirmations_count": confirmations,
            "corrected_at": NOW,
        },
    )


@_async_test
async def test_snapshot_evaluation_correction_and_cancellation_drive_event_and_week(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    metrics = _Metrics(integration_settings)
    event = event_entity(start_at=START_AT, end_at=START_AT + timedelta(hours=3))
    facts = make_event_facts(event_id=event.id, start_at=START_AT, capacity=10)
    metrics.events.facts[event.id] = facts

    async with metrics.harness:
        await metrics.deliver(
            event_start_snapshotted_event(
                event.id, going_count=8, confirmed_count=5, capacity=10, snapshotted_at=START_AT
            )
        )
        snapshot = await metrics.row(event.id)
        assert snapshot is not None
        assert (snapshot["participants_at_start"], snapshot["fill_rate_percent"]) == (8, 80)
        assert snapshot["recording_status"] == "pending"
        assert await metrics.weeks() == {}

        await metrics.deliver(_evaluated(event.id, event.organizer_id, 4, 5))
        evaluated = await metrics.row(event.id)
        assert evaluated is not None
        assert (
            evaluated["recording_status"],
            evaluated["participant_records"],
            evaluated["author_record"],
            evaluated["confirmations"],
            evaluated["attendance_rate_percent"],
            evaluated["fill_rate_percent"],
            evaluated["week_start"],
            evaluated["updated_at"],
        ) == ("recorded", 4, True, 5, 80, 80, WEEK, NOW)
        assert await metrics.weeks() == {WEEK: 5}

        # A staff correction after the window reaches the closed week (BRQ-06 A8).
        await metrics.deliver(_corrected(event.id, event.organizer_id, START_AT, 2, 3))
        corrected = await metrics.row(event.id)
        assert corrected is not None
        assert (corrected["participant_records"], corrected["attendance_rate_percent"]) == (2, 67)
        assert await metrics.weeks() == {WEEK: 3}

        await metrics.deliver(
            event_cancelled_event(
                event,
                previous_state=EventState.PUBLISHED,
                reason_code="organizer_cancelled",
                reason_text=None,
                cancelled_by="organizer",
                counted_in_reputation=True,
                joined_user_ids=(uuid4(),),
                waitlisted_user_ids=(),
                cancelled_at=NOW,
            )
        )
        assert await metrics.row(event.id) is None
        assert await metrics.weeks() == {WEEK: 0}

    columns = await _columns(integration_session_maker)
    assert not any("user" in column or "organizer" in column for column in columns)


@_async_test
async def test_concurrent_evaluations_of_one_week_sum_every_event(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    metrics = _Metrics(integration_settings)
    organizer = uuid4()
    events = [make_event_facts(start_at=START_AT + timedelta(hours=hour)) for hour in range(6)]
    for facts in events:
        metrics.events.facts[facts.event_id] = facts

    async with metrics.harness:
        for facts in events:
            await metrics.emit(_evaluated(facts.event_id, organizer, 2, 4))
        await metrics.harness.run_until_idle()

        # Each recorded event: 2 participant records + the Organizer's record.
        assert await metrics.weeks() == {WEEK: 18}
        rows = await metrics.harness.scalar("SELECT count(*) FROM analytics_event_metrics")
        assert rows == len(events)


@_async_test
async def test_a_late_evaluation_never_overwrites_an_earlier_applied_correction(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    metrics = _Metrics(integration_settings)
    facts = make_event_facts()
    metrics.events.facts[facts.event_id] = facts
    organizer = uuid4()

    async with metrics.harness:
        await metrics.deliver(_corrected(facts.event_id, organizer, START_AT, 2, 3))
        await metrics.deliver(_evaluated(facts.event_id, organizer, 4, 5))

        row = await metrics.row(facts.event_id)
        assert row is not None
        assert (row["participant_records"], row["attendance_rate_percent"]) == (2, 67)
        assert await metrics.weeks() == {WEEK: 3}


@_async_test
async def test_an_event_unknown_to_events_is_dead_lettered_and_writes_nothing(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    metrics = _Metrics(integration_settings)

    async def dead_lettered() -> bool:
        return bool(await metrics.harness.count("outbox_dead_letters"))

    async with metrics.harness:
        await metrics.emit(_evaluated(uuid4(), uuid4(), 2, 4))
        # Every retry raises: the delivery ends as a dead letter, never as an invented row.
        await metrics.harness.run_until(dead_lettered, timeout=60.0)

        assert await metrics.harness.scalar("SELECT count(*) FROM analytics_event_metrics") == 0
        assert await metrics.weeks() == {}
        dead = await metrics.harness.rows("SELECT subscriber FROM outbox_dead_letters")
        assert [row.subscriber for row in dead] == ["analytics.upsert_metrics_on_evaluated"]


async def _columns(maker: SessionMaker) -> list[str]:
    async with maker() as session:
        result = await session.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name IN ('analytics_event_metrics', 'analytics_weekly_metrics')"
            )
        )
        return [row[0] for row in result]
