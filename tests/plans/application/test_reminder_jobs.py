"""Reminder delivery (story 18-6; BRQ-08 S2 steps 1-2, A6, AC5, AC7, 4.9; `plans.md` §7;
`_lifecycle.md` T5, T7; AD-16; Decision D-18). Job args arrive as the JSON text the outbox
stores. The worker runs are in the integration suite."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts import plans_events
from app.common.contracts.event_membership import ViewerRelation
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.jobs import (
    SWEEP_REMINDERS_CRON,
    build_plans_jobs,
    send_reminder_job,
)
from app.modules.plans.application.use_cases.collect_due_reminders import (
    SWEEP_BATCH_LIMIT,
    CollectDueRemindersUseCase,
)
from app.modules.plans.application.use_cases.send_reminder import SendReminderUseCase
from app.modules.plans.domain.entities import PlanReminder
from app.modules.plans.domain.enums import ReminderKind, ReminderStatus
from app.modules.plans.domain.events import PLANS_EVENTS, reminder_due_event
from app.modules.plans.domain.rules.reminders import FireCheck
from tests.plans.fakes import (
    NOW,
    FakeAccountReader,
    FakeEventReader,
    FakeMembershipReader,
    InMemoryPlanItemRepository,
    InMemoryPlanReminderRepository,
    RecordingOutbox,
    make_event_facts,
    make_reminder,
)

START = NOW + timedelta(hours=2)  # the r2 reminder is due now


class _Clock:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        self.calls += 1
        return NOW


class _World:
    def __init__(self, *, state: Any = "published", kind: ReminderKind = ReminderKind.R2) -> None:
        self.facts = make_event_facts(start_at=START, state=state)
        self.event_id = self.facts.event_id
        self.user_id = uuid4()
        offset = timedelta(hours=24 if kind is ReminderKind.R24 else 2)
        self.reminder = make_reminder(
            user_id=self.user_id, event_id=self.event_id, kind=kind, fire_at=START - offset
        )
        self.reminders = InMemoryPlanReminderRepository(self.reminder)
        self.events = FakeEventReader(self.facts)
        self.memberships = FakeMembershipReader()
        self.memberships.set_relation(self.event_id, self.user_id, ViewerRelation.GOING)
        self.outbox = RecordingOutbox()
        self.clock = _Clock()
        self.deps = PlansDeps(
            items_for=lambda _session: InMemoryPlanItemRepository(),
            accounts_for=lambda _session: FakeAccountReader(),
            events_for=lambda _session: self.events,
            memberships_for=lambda _session: self.memberships,
            outbox_for=lambda _session: self.outbox,
            clock=self.clock,
            reminders_for=lambda _session: self.reminders,
        )

    def send(self, fire_at: datetime | None = None) -> FireCheck:
        return asyncio.run(
            SendReminderUseCase(
                self.reminders, self.events, self.memberships, self.outbox, clock=self.clock
            ).execute(self.reminder.id, fire_at or self.reminder.fire_at)
        )

    def row(self) -> PlanReminder:
        return self.reminders.rows[self.reminder.id]

    def assert_untouched(self) -> None:
        assert self.row() == self.reminder
        assert self.outbox.events == []


@pytest.mark.parametrize("kind", list(ReminderKind))
def test_a_due_reminder_emits_reminder_due_with_ids_only_and_is_sent(kind: ReminderKind) -> None:
    world = _World(kind=kind)

    assert world.send() is FireCheck.DUE

    assert world.row() == replace(world.reminder, status=ReminderStatus.SENT, sent_at=NOW)
    [event] = world.outbox.events
    assert (event.name, event.version, event.aggregate_type, event.aggregate_id) == (
        "plans.reminder.due",
        1,
        "reminder",
        world.reminder.id,
    )
    assert event.payload == {
        "reminder_id": world.reminder.id,
        "user_id": world.user_id,
        "event_id": world.event_id,
        "kind": kind.value,
        "fire_at": world.reminder.fire_at,
    }
    assert world.reminders.locked == [(world.user_id, world.event_id)]
    assert world.clock.calls == 1


def test_a_second_run_of_a_sent_reminder_is_a_no_op() -> None:
    world = _World()
    world.send()

    assert world.send() is FireCheck.NOT_SCHEDULED
    assert len(world.outbox.events) == 1


@pytest.mark.parametrize("status", [ReminderStatus.SENT, ReminderStatus.CANCELLED])
def test_a_reminder_no_longer_scheduled_is_a_no_op(status: ReminderStatus) -> None:
    world = _World()
    world.reminder = world.reminders.rows[world.reminder.id] = replace(
        world.reminder, status=status
    )

    assert world.send() is FireCheck.NOT_SCHEDULED
    world.assert_untouched()


def test_a_deleted_reminder_is_a_no_op() -> None:
    world = _World()
    del world.reminders.rows[world.reminder.id]

    assert world.send() is FireCheck.NOT_SCHEDULED
    assert world.outbox.events == []


def test_the_run_of_a_moved_reminder_is_a_no_op() -> None:
    world = _World()

    assert world.send(world.reminder.fire_at - timedelta(hours=1)) is FireCheck.MOVED
    world.assert_untouched()


@pytest.mark.parametrize("state", ["hidden", "under_review", "draft"])
def test_a_frozen_event_keeps_the_reminder_scheduled(state: str) -> None:
    world = _World(state=state)

    assert world.send() is FireCheck.NOT_PUBLISHED
    world.assert_untouched()


@pytest.mark.parametrize("state", ["cancelled", "completed"])
def test_a_cancelled_or_completed_event_is_a_no_op(state: str) -> None:
    world = _World(state=state)

    assert world.send() is FireCheck.NOT_PUBLISHED
    world.assert_untouched()


def test_an_unknown_event_is_a_no_op() -> None:
    world = _World()
    world.events.events.clear()

    assert world.send() is FireCheck.NO_EVENT
    world.assert_untouched()


def test_a_moved_start_not_yet_applied_to_the_row_is_a_no_op() -> None:
    world = _World()
    world.events.add(replace(world.facts, start_at=START + timedelta(hours=1)))

    assert world.send() is FireCheck.START_CHANGED
    world.assert_untouched()


@pytest.mark.parametrize(
    "relation", [ViewerRelation.NONE, ViewerRelation.WAITLISTED, ViewerRelation.PENDING]
)
def test_a_user_who_is_no_longer_going_is_a_no_op(relation: ViewerRelation) -> None:
    world = _World()
    world.memberships.set_relation(world.event_id, world.user_id, relation)

    assert world.send() is FireCheck.NOT_GOING
    world.assert_untouched()


def test_the_job_reads_its_json_args() -> None:
    world = _World()
    job = send_reminder_job(world.deps)
    args = {
        "reminder_id": str(world.reminder.id),
        "fire_at": world.reminder.fire_at.astimezone(UTC).isoformat(),
    }

    asyncio.run(job.handler(None, args))  # type: ignore[arg-type]

    assert (job.name, job.cron) == ("plans.send_reminder", None)
    assert world.row().status is ReminderStatus.SENT


def test_the_module_has_the_send_job_and_the_sweep_every_minute() -> None:
    jobs = build_plans_jobs(_World().deps)

    assert [(job.name, job.cron) for job in jobs] == [
        ("plans.send_reminder", None),
        ("plans.sweep_reminders", "* * * * *"),
    ]
    assert SWEEP_REMINDERS_CRON == "* * * * *"


def test_plans_declares_the_event_notifications_imports() -> None:
    assert [(d.name, d.version) for d in PLANS_EVENTS] == [
        (plans_events.REMINDER_DUE, plans_events.REMINDER_DUE_VERSION)
    ]
    assert reminder_due_event(make_reminder()).name == plans_events.REMINDER_DUE


# --- the sweep's listing (Decision D-18) ---


def _collect(reminders: InMemoryPlanReminderRepository) -> list[UUID]:
    due = asyncio.run(CollectDueRemindersUseCase(reminders).execute(NOW))
    return [row.id for row in due]


def test_the_sweep_cancels_reminders_more_than_15_minutes_late_and_lists_the_due_ones() -> None:
    too_late = make_reminder(fire_at=NOW - timedelta(minutes=15, seconds=1))
    at_limit = make_reminder(fire_at=NOW - timedelta(minutes=15))
    late = make_reminder(fire_at=NOW - timedelta(minutes=1))
    now = make_reminder(fire_at=NOW)
    ahead = make_reminder(fire_at=NOW + timedelta(seconds=1))
    sent = make_reminder(fire_at=NOW - timedelta(hours=1), status=ReminderStatus.SENT)
    reminders = InMemoryPlanReminderRepository(too_late, at_limit, late, now, ahead, sent)

    assert _collect(reminders) == [at_limit.id, late.id, now.id]

    assert reminders.rows[too_late.id] == replace(
        too_late, status=ReminderStatus.CANCELLED, cancelled_at=NOW
    )
    assert reminders.rows[sent.id] == sent
    assert reminders.rows[ahead.id] == ahead


def test_the_sweep_lists_at_most_one_batch() -> None:
    rows = [make_reminder(fire_at=NOW - timedelta(seconds=i)) for i in range(SWEEP_BATCH_LIMIT + 1)]
    reminders = InMemoryPlanReminderRepository(*rows)

    assert len(_collect(reminders)) == SWEEP_BATCH_LIMIT
