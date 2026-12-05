"""Reminder scheduling on PostgreSQL (story 18-5).

The payloads are built by the producers' own builders (participations, events and users domain
events) and go through the outbox and a real worker into the plans reminder subscribers, over the
real item and reminder repositories. `EventReader`, `EventMembershipReader` and `AccountReader` are
doubles. `plans.send_reminder` is registered here as a no-op stand-in (its handler is story 18-6),
so the dispatcher defers the requests into procrastinate with their `schedule_at` and
`queueing_lock`; the jobs are scheduled in the future and never run. Every repository method of
the story has one real-database test."""

import asyncio
import functools
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.event_membership import ViewerRelation
from app.common.events.envelope import DomainEvent
from app.common.events.jobs import JobDefinition
from app.core.dependencies import build_event_registry
from app.core.outbox.store import OutboxStore
from app.modules.events.domain.enums import EventState, PublishVia
from app.modules.events.domain.events import (
    event_cancelled_event,
    event_changed_event,
    event_published_event,
)
from app.modules.participations.domain.events import (
    participation_ended_event,
    participation_joined_event,
)
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.subscribers.reminders import build_reminders_subscribers
from app.modules.plans.domain.entities import PlanReminder
from app.modules.plans.domain.enums import ReminderKind, ReminderStatus
from app.modules.plans.domain.events import SEND_REMINDER_JOB_NAME
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_item_repository import (
    SqlAlchemyPlanItemRepository,
)
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_reminder_repository import (
    SqlAlchemyPlanReminderRepository,
)
from app.modules.users.domain.events import user_deleted_event
from tests.events.application.entity_support import event_entity
from tests.outbox_harness import OutboxHarness
from tests.plans.fakes import (
    NOW,
    FakeAccountReader,
    FakeEventReader,
    FakeMembershipReader,
    make_event_facts,
    make_reminder,
)
from tests.plans.participations_events import PAYLOAD_START, participation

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


async def _of(maker: SessionMaker, user_id: UUID, event_id: UUID) -> list[PlanReminder]:
    async with maker() as session:
        return list(
            await SqlAlchemyPlanReminderRepository(session).list_by_user_event(user_id, event_id)
        )


def _scheduled(rows: list[PlanReminder]) -> dict[ReminderKind, PlanReminder]:
    return {row.kind: row for row in rows if row.status is ReminderStatus.SCHEDULED}


# --- repository methods (one real-database test each) ---


@_async_test
async def test_add_and_list_by_user_event_return_every_status_of_one_pair_oldest_first(
    integration_session_maker: SessionMaker,
) -> None:
    user_id, event_id = uuid4(), uuid4()
    sent = make_reminder(
        user_id=user_id, event_id=event_id, status=ReminderStatus.SENT, created_at=NOW
    )
    scheduled = make_reminder(
        user_id=user_id, event_id=event_id, created_at=NOW + timedelta(minutes=1)
    )
    other_event = make_reminder(user_id=user_id)
    other_user = make_reminder(event_id=event_id)
    await _store(integration_session_maker, scheduled, sent, other_event, other_user)

    async with integration_session_maker() as session:
        rows = await SqlAlchemyPlanReminderRepository(session).list_by_user_event(
            user_id, event_id, for_update=True
        )
        await session.rollback()

    assert list(rows) == [sent, scheduled]


@_async_test
async def test_reschedule_moves_only_a_scheduled_reminder(
    integration_session_maker: SessionMaker,
) -> None:
    scheduled = make_reminder()
    sent = make_reminder(status=ReminderStatus.SENT)
    await _store(integration_session_maker, scheduled, sent)
    fire_at = NOW + timedelta(days=3)

    async with integration_session_maker() as session:
        repository = SqlAlchemyPlanReminderRepository(session)
        moved = await repository.reschedule(scheduled.id, fire_at, NOW)
        not_moved = await repository.reschedule(sent.id, fire_at, NOW)
        await session.commit()

    assert (moved, not_moved) == (True, False)
    assert await _of(integration_session_maker, scheduled.user_id, scheduled.event_id) == [
        replace(scheduled, fire_at=fire_at, rescheduled_at=NOW)
    ]
    assert await _of(integration_session_maker, sent.user_id, sent.event_id) == [sent]


@_async_test
async def test_cancel_cancels_only_the_given_scheduled_reminders(
    integration_session_maker: SessionMaker,
) -> None:
    target = make_reminder()
    sent = make_reminder(status=ReminderStatus.SENT)
    untouched = make_reminder()
    await _store(integration_session_maker, target, sent, untouched)

    async with integration_session_maker() as session:
        repository = SqlAlchemyPlanReminderRepository(session)
        cancelled = await repository.cancel([target.id, sent.id], NOW)
        none = await repository.cancel([], NOW)
        await session.commit()

    assert (cancelled, none) == (1, 0)
    assert await _of(integration_session_maker, target.user_id, target.event_id) == [
        replace(target, status=ReminderStatus.CANCELLED, cancelled_at=NOW)
    ]
    assert await _of(integration_session_maker, sent.user_id, sent.event_id) == [sent]
    assert await _of(integration_session_maker, untouched.user_id, untouched.event_id) == [
        untouched
    ]


@_async_test
async def test_cancel_by_event_cancels_the_scheduled_reminders_of_the_event_only(
    integration_session_maker: SessionMaker,
) -> None:
    event_id = uuid4()
    first = make_reminder(event_id=event_id)
    second = make_reminder(event_id=event_id, kind=ReminderKind.R2)
    sent = make_reminder(event_id=event_id, status=ReminderStatus.SENT)
    other = make_reminder()
    await _store(integration_session_maker, first, second, sent, other)

    async with integration_session_maker() as session:
        cancelled = await SqlAlchemyPlanReminderRepository(session).cancel_by_event(event_id, NOW)
        await session.commit()

    assert cancelled == 2
    for row in (first, second):
        assert await _of(integration_session_maker, row.user_id, row.event_id) == [
            replace(row, status=ReminderStatus.CANCELLED, cancelled_at=NOW)
        ]
    assert await _of(integration_session_maker, sent.user_id, sent.event_id) == [sent]
    assert await _of(integration_session_maker, other.user_id, other.event_id) == [other]


@_async_test
async def test_delete_by_user_removes_every_reminder_of_the_user_only(
    integration_session_maker: SessionMaker,
) -> None:
    user_id = uuid4()
    own = (
        make_reminder(user_id=user_id),
        make_reminder(user_id=user_id, status=ReminderStatus.SENT),
        make_reminder(user_id=user_id, status=ReminderStatus.CANCELLED),
    )
    other = make_reminder(event_id=own[0].event_id)
    await _store(integration_session_maker, *own, other)

    async with integration_session_maker() as session:
        deleted = await SqlAlchemyPlanReminderRepository(session).delete_by_user(user_id)
        await session.commit()

    assert deleted == 3
    for row in own:
        assert await _of(integration_session_maker, row.user_id, row.event_id) == []
    assert await _of(integration_session_maker, other.user_id, other.event_id) == [other]


# --- producer payloads through the worker ---


async def _no_op(_session: AsyncSession, _args: Mapping[str, Any]) -> None:
    """Stand-in for the story 18-6 handler; the jobs are scheduled in the future and never run."""


class _Scheduling:
    """A worker with the plans reminder subscribers over the real repositories."""

    def __init__(self, settings: Any) -> None:
        self.events = FakeEventReader()
        self.accounts = FakeAccountReader()
        self.memberships = FakeMembershipReader()
        registry = build_event_registry()
        deps = PlansDeps(
            items_for=SqlAlchemyPlanItemRepository,
            accounts_for=lambda _session: self.accounts,
            events_for=lambda _session: self.events,
            memberships_for=lambda _session: self.memberships,
            outbox_for=lambda session: OutboxStore(session, registry),
            clock=lambda: datetime.now(UTC),
            reminders_for=SqlAlchemyPlanReminderRepository,
        )
        self.harness = OutboxHarness(
            settings,
            events=registry,
            jobs=(JobDefinition(name=SEND_REMINDER_JOB_NAME, handler=_no_op),),
            subscribers=build_reminders_subscribers(deps),
        )

    async def deliver(self, event: DomainEvent) -> None:
        await self.harness.emit(
            event.aggregate_id, name=event.name, version=event.version, payload=event.payload
        )

        async def delivered() -> bool:
            """Every outbox row dispatched and every run done but the queued reminders."""
            undispatched = await self.harness.scalar(
                "SELECT count(*) FROM outbox_events WHERE dispatched_at IS NULL"
            )
            active = await self.harness.scalar(
                "SELECT count(*) FROM procrastinate_jobs"
                " WHERE status IN ('todo', 'doing') AND task_name <> :name",
                name=SEND_REMINDER_JOB_NAME,
            )
            return int(undispatched) == 0 and int(active) == 0

        await self.harness.run_until(delivered)

    async def jobs(self, reminders: list[PlanReminder]) -> list[tuple[str, datetime, str]]:
        """The queued `plans.send_reminder` runs of the reminders: id, time and lock."""
        ids = [str(row.id) for row in reminders]
        rows = await self.harness.rows(
            """
            SELECT args->>'reminder_id', scheduled_at, queueing_lock FROM procrastinate_jobs
            WHERE task_name = :name AND args->>'reminder_id' = ANY(:ids)
            ORDER BY id
            """,
            name=SEND_REMINDER_JOB_NAME,
            ids=ids,
        )
        return [(row[0], row[1], row[2]) for row in rows]


def _lock(reminder: PlanReminder, fire_at: datetime) -> str:
    return f"{SEND_REMINDER_JOB_NAME}:{reminder.id}:{fire_at.astimezone(UTC).isoformat()}"


@_async_test
async def test_a_join_schedules_the_reminders_a_move_reschedules_them_and_a_leave_cancels(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    scheduling = _Scheduling(integration_settings)
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(days=3)
    event = event_entity(
        state=EventState.PUBLISHED, start_at=start, end_at=start + timedelta(hours=2)
    )
    facts = scheduling.events.add(
        make_event_facts(event_id=event.id, organizer_id=event.organizer_id, start_at=start)
    )
    user_id = uuid4()
    scheduling.memberships.set_relation(event.id, user_id, ViewerRelation.GOING)
    joined = participation(event.id, user_id)

    async with scheduling.harness:
        await scheduling.deliver(
            participation_joined_event(joined, joined_at=NOW, event_start_at=PAYLOAD_START)
        )
        first = _scheduled(await _of(integration_session_maker, user_id, event.id))
        first_jobs = await scheduling.jobs(list(first.values()))

        moved = scheduling.events.add(
            replace(facts, start_at=start + timedelta(hours=2), end_at=start + timedelta(hours=4))
        )
        await scheduling.deliver(
            event_changed_event(
                event,
                changed_fields=("start_at", "end_at"),
                old={"start_at": start, "end_at": start + timedelta(hours=2)},
                new={"start_at": PAYLOAD_START, "end_at": PAYLOAD_START + timedelta(hours=2)},
                schedule_or_place_changed=True,
                capacity_old=event.capacity,
                joined_user_ids=(user_id,),
                waitlisted_user_ids=(),
                changed_at=NOW,
            )
        )
        second = _scheduled(await _of(integration_session_maker, user_id, event.id))
        second_jobs = await scheduling.jobs(list(second.values()))

        scheduling.memberships.set_relation(event.id, user_id, ViewerRelation.NONE)
        await scheduling.deliver(
            participation_ended_event(
                joined, was_confirmed=False, after_organizer_change=False, ended_at=NOW
            )
        )
        last = await _of(integration_session_maker, user_id, event.id)

    assert {kind: row.fire_at for kind, row in first.items()} == {
        ReminderKind.R24: start - timedelta(hours=24),
        ReminderKind.R2: start - timedelta(hours=2),
    }
    assert sorted(first_jobs) == sorted(
        (str(row.id), row.fire_at, _lock(row, row.fire_at)) for row in first.values()
    )
    assert {kind: row.id for kind, row in second.items()} == {
        kind: row.id for kind, row in first.items()
    }
    for kind, offset in ((ReminderKind.R24, 24), (ReminderKind.R2, 2)):
        assert second[kind].fire_at == moved.start_at - timedelta(hours=offset)
        assert second[kind].rescheduled_at is not None
    assert sorted(second_jobs) == sorted(
        [
            *first_jobs,
            *((str(row.id), row.fire_at, _lock(row, row.fire_at)) for row in second.values()),
        ]
    )
    assert {row.status for row in last} == {ReminderStatus.CANCELLED}
    assert len(last) == 2


@_async_test
async def test_a_resume_queues_no_duplicate_and_a_cancellation_then_deletion_clear_them(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    scheduling = _Scheduling(integration_settings)
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(days=3)
    event = event_entity(
        state=EventState.PUBLISHED, start_at=start, end_at=start + timedelta(hours=2)
    )
    facts = scheduling.events.add(
        make_event_facts(event_id=event.id, organizer_id=event.organizer_id, start_at=start)
    )
    user_id = uuid4()
    scheduling.memberships.set_relation(event.id, user_id, ViewerRelation.GOING)

    async with scheduling.harness:
        await scheduling.deliver(
            participation_joined_event(
                participation(event.id, user_id), joined_at=NOW, event_start_at=PAYLOAD_START
            )
        )
        rows = await _of(integration_session_maker, user_id, event.id)
        queued = await scheduling.jobs(rows)
        await scheduling.deliver(
            event_published_event(
                event, via=PublishVia.RESTORED, is_resume=True, published_at=NOW, review_round=0
            )
        )
        after_resume = await scheduling.jobs(rows)

        scheduling.events.add(replace(facts, state="cancelled", cancelled_at=NOW))
        await scheduling.deliver(
            event_cancelled_event(
                event,
                previous_state=EventState.PUBLISHED,
                reason_code="organizer_cancelled",
                reason_text=None,
                cancelled_by="organizer",
                counted_in_reputation=True,
                joined_user_ids=(user_id,),
                waitlisted_user_ids=(),
                cancelled_at=NOW,
            )
        )
        cancelled = await _of(integration_session_maker, user_id, event.id)
        await scheduling.deliver(
            user_deleted_event(user_id=user_id, deleted_at=NOW, held_scopes=())
        )

    assert len(queued) == 2
    assert after_resume == queued
    assert [row.status for row in cancelled] == [ReminderStatus.CANCELLED] * 2
    assert await _of(integration_session_maker, user_id, event.id) == []
