"""Reminder delivery on PostgreSQL (story 18-6; `plans.md` §7; AD-16; Decision D-18).

`plans.send_reminder` runs in a real worker over the real reminder repository and outbox;
`EventReader` and `EventMembershipReader` are doubles. The tests wait for the job run of the
reminder under test and check its effect (the row and the emitted `plans.reminder.due`), never
how many runs the worker made. The sweep's handler runs on a session of the integration engine.
Every repository method of the story has one real-database test."""

import asyncio
import functools
import json
from collections.abc import Callable, Coroutine
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.event_membership import ViewerRelation
from app.core.dependencies import build_event_registry
from app.core.outbox.store import OutboxStore
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.jobs import send_reminder_job, sweep_reminders_job
from app.modules.plans.domain.entities import PlanReminder
from app.modules.plans.domain.enums import ReminderKind, ReminderStatus
from app.modules.plans.domain.events import send_reminder_request
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_item_repository import (
    SqlAlchemyPlanItemRepository,
)
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_reminder_repository import (
    SqlAlchemyPlanReminderRepository,
)
from tests.outbox_harness import OutboxHarness
from tests.plans.fakes import (
    NOW,
    FakeAccountReader,
    FakeEventReader,
    FakeMembershipReader,
    make_event_facts,
    make_reminder,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


async def _store(maker: SessionMaker, *reminders: PlanReminder) -> None:
    async with maker() as session:
        repository = SqlAlchemyPlanReminderRepository(session)
        for reminder in reminders:
            await repository.add(reminder)
        await session.commit()


async def _get(maker: SessionMaker, reminder_id: UUID) -> PlanReminder | None:
    async with maker() as session:
        return await SqlAlchemyPlanReminderRepository(session).get(reminder_id)


# --- repository methods (one real-database test each) ---


@_async_test
async def test_get_returns_one_reminder_of_any_status_or_none(
    integration_session_maker: SessionMaker,
) -> None:
    sent = make_reminder(status=ReminderStatus.SENT)
    await _store(integration_session_maker, sent)

    async with integration_session_maker() as session:
        repository = SqlAlchemyPlanReminderRepository(session)
        locked = await repository.get(sent.id, for_update=True)
        missing = await repository.get(uuid4())
        await session.rollback()

    assert (locked, missing) == (sent, None)


@_async_test
async def test_mark_sent_changes_only_a_scheduled_reminder(
    integration_session_maker: SessionMaker,
) -> None:
    scheduled = make_reminder()
    cancelled = make_reminder(status=ReminderStatus.CANCELLED)
    await _store(integration_session_maker, scheduled, cancelled)

    async with integration_session_maker() as session:
        repository = SqlAlchemyPlanReminderRepository(session)
        marked = await repository.mark_sent(scheduled.id, NOW)
        not_marked = await repository.mark_sent(cancelled.id, NOW)
        await session.commit()

    assert (marked, not_marked) == (True, False)
    assert await _get(integration_session_maker, scheduled.id) == replace(
        scheduled, status=ReminderStatus.SENT, sent_at=NOW
    )
    assert await _get(integration_session_maker, cancelled.id) == cancelled


@_async_test
async def test_cancel_overdue_and_list_due_take_only_scheduled_rows_by_time(
    integration_session_maker: SessionMaker,
) -> None:
    now = NOW
    overdue = make_reminder(fire_at=now - timedelta(minutes=16))
    due_first = make_reminder(fire_at=now - timedelta(minutes=10))
    due_second = make_reminder(fire_at=now)
    ahead = make_reminder(fire_at=now + timedelta(seconds=1))
    sent = make_reminder(fire_at=now - timedelta(minutes=30), status=ReminderStatus.SENT)
    await _store(integration_session_maker, ahead, due_second, overdue, sent, due_first)

    async with integration_session_maker() as session:
        repository = SqlAlchemyPlanReminderRepository(session)
        cancelled = await repository.cancel_overdue(now - timedelta(minutes=15), now)
        due = await repository.list_due(now, 10)
        first = await repository.list_due(now, 1)
        await session.commit()

    assert cancelled == 1
    assert await _get(integration_session_maker, overdue.id) == replace(
        overdue, status=ReminderStatus.CANCELLED, cancelled_at=now
    )
    assert await _get(integration_session_maker, sent.id) == sent
    assert [row.id for row in due] == [due_first.id, due_second.id]
    assert [row.id for row in first] == [due_first.id]


# --- the jobs ---


class _Delivery:
    """A worker with the real `plans.send_reminder` over the real repositories."""

    def __init__(self, settings: Any, maker: SessionMaker) -> None:
        self.maker = maker
        self.events = FakeEventReader()
        self.memberships = FakeMembershipReader()
        registry = build_event_registry()
        self.deps = PlansDeps(
            items_for=SqlAlchemyPlanItemRepository,
            accounts_for=lambda _session: FakeAccountReader(),
            events_for=lambda _session: self.events,
            memberships_for=lambda _session: self.memberships,
            outbox_for=lambda session: OutboxStore(session, registry),
            clock=lambda: datetime.now(UTC),
            reminders_for=SqlAlchemyPlanReminderRepository,
        )
        self.harness = OutboxHarness(
            settings, events=registry, jobs=(send_reminder_job(self.deps),)
        )

    async def going_reminder(self, *, state: Any = "published") -> PlanReminder:
        """A scheduled r2 reminder of a going user, due now."""
        start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=2)
        facts = self.events.add(make_event_facts(start_at=start, state=state))
        reminder = make_reminder(
            event_id=facts.event_id, kind=ReminderKind.R2, fire_at=start - timedelta(hours=2)
        )
        self.memberships.set_relation(facts.event_id, reminder.user_id, ViewerRelation.GOING)
        await _store(self.maker, reminder)
        return reminder

    async def run(self, reminder: PlanReminder, fire_at: datetime) -> None:
        """Request the run of `reminder` at `fire_at` (due now) and run the worker until the
        queue is idle (each test starts on truncated tables)."""
        request = send_reminder_request(reminder.id, fire_at)
        await self.harness.request_job(
            request.job_name,
            args=request.args,
            schedule_at=datetime.now(UTC),
            queueing_lock=request.queueing_lock,
        )
        await self.harness.run_until_idle()

    async def due_events(self, reminder: PlanReminder) -> list[dict[str, Any]]:
        rows = await self.harness.rows(
            "SELECT version, payload FROM outbox_events"
            " WHERE name = 'plans.reminder.due' AND aggregate_id = :id",
            id=reminder.id,
        )
        return [
            {"version": row[0], **(row[1] if isinstance(row[1], dict) else json.loads(row[1]))}
            for row in rows
        ]


@_async_test
async def test_a_due_reminder_is_sent_once_with_ids_only(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    delivery = _Delivery(integration_settings, integration_session_maker)
    reminder = await delivery.going_reminder()

    async with delivery.harness:
        await delivery.run(reminder, reminder.fire_at)
        row = await _get(integration_session_maker, reminder.id)
        events = await delivery.due_events(reminder)

    assert row is not None
    assert row.status is ReminderStatus.SENT
    assert row.sent_at is not None
    assert events == [
        {
            "version": 1,
            "reminder_id": str(reminder.id),
            "user_id": str(reminder.user_id),
            "event_id": str(reminder.event_id),
            "kind": "r2",
            "fire_at": reminder.fire_at.astimezone(UTC).isoformat(),
        }
    ]


@_async_test
async def test_a_frozen_event_leaves_the_reminder_scheduled(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    delivery = _Delivery(integration_settings, integration_session_maker)
    reminder = await delivery.going_reminder(state="hidden")

    async with delivery.harness:
        await delivery.run(reminder, reminder.fire_at)
        row = await _get(integration_session_maker, reminder.id)
        events = await delivery.due_events(reminder)

    assert row == reminder
    assert events == []


@_async_test
async def test_the_run_of_a_moved_start_is_a_no_op_and_the_new_run_sends(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    delivery = _Delivery(integration_settings, integration_session_maker)
    reminder = await delivery.going_reminder()
    old_fire_at = reminder.fire_at - timedelta(hours=1)  # the run queued before the move

    async with delivery.harness:
        await delivery.run(reminder, old_fire_at)
        after_old = await _get(integration_session_maker, reminder.id)
        events_after_old = await delivery.due_events(reminder)
        await delivery.run(reminder, reminder.fire_at)
        after_new = await _get(integration_session_maker, reminder.id)

    assert after_old == reminder
    assert events_after_old == []
    assert after_new is not None
    assert after_new.status is ReminderStatus.SENT


@_async_test
async def test_a_user_who_left_gets_no_reminder(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    delivery = _Delivery(integration_settings, integration_session_maker)
    reminder = await delivery.going_reminder()
    delivery.memberships.set_relation(reminder.event_id, reminder.user_id, ViewerRelation.NONE)

    async with delivery.harness:
        await delivery.run(reminder, reminder.fire_at)
        row = await _get(integration_session_maker, reminder.id)
        events = await delivery.due_events(reminder)

    assert row == reminder
    assert events == []


@_async_test
async def test_the_sweep_sends_a_late_reminder_and_cancels_one_past_15_minutes(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    delivery = _Delivery(integration_settings, integration_session_maker)
    late = await delivery.going_reminder()
    tick = late.fire_at + timedelta(minutes=5)
    too_late = make_reminder(fire_at=tick - timedelta(minutes=20))
    frozen = await delivery.going_reminder(state="under_review")
    await _store(integration_session_maker, too_late)

    async with integration_session_maker() as session:
        await sweep_reminders_job(delivery.deps).handler(
            session, {"timestamp": int(tick.timestamp())}
        )
        await session.commit()

    sent = await _get(integration_session_maker, late.id)
    cancelled = await _get(integration_session_maker, too_late.id)
    assert sent is not None
    assert sent.status is ReminderStatus.SENT
    assert len(await delivery.due_events(late)) == 1
    assert cancelled == replace(too_late, status=ReminderStatus.CANCELLED, cancelled_at=tick)
    assert await _get(integration_session_maker, frozen.id) == frozen
