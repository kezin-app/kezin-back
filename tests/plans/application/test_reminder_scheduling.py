"""Reminder scheduling (story 18-5; BRQ-08 S2, A3-A6, R3, AC5-AC7; `plans.md` §2, §3, §6.2, §7;
`_lifecycle.md` T4, T7, T8). Participation payloads come from the producer's builders through
the JSON conversion; events payloads follow `_events.md` as JSON text. The worker run is in the
integration suite."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from app.common.contracts.event_membership import ViewerRelation
from app.common.events.envelope import EventEnvelope
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.subscribers import build_plans_subscribers
from app.modules.plans.application.subscribers.reminders import build_reminders_subscribers
from app.modules.plans.domain.entities import PlanReminder
from app.modules.plans.domain.enums import ReminderKind, ReminderStatus
from app.modules.plans.domain.events import send_reminder_request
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
from tests.plans.participations_events import PAYLOAD_START, ended, joined, participation

START = NOW + timedelta(days=2)


class _Clock:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> Any:
        self.calls += 1
        return NOW


class _World:
    def __init__(self, *, start: Any = START, state: Any = "published") -> None:
        self.items = InMemoryPlanItemRepository()
        self.reminders = InMemoryPlanReminderRepository()
        self.accounts = FakeAccountReader()
        self.memberships = FakeMembershipReader()
        self.outbox = RecordingOutbox()
        self.clock = _Clock()
        self.facts = make_event_facts(start_at=start, state=state)
        self.event_id = self.facts.event_id
        self.events = FakeEventReader(self.facts)
        self.deps = PlansDeps(
            items_for=lambda _session: self.items,
            accounts_for=lambda _session: self.accounts,
            events_for=lambda _session: self.events,
            memberships_for=lambda _session: self.memberships,
            outbox_for=lambda _session: self.outbox,
            clock=self.clock,
            reminders_for=lambda _session: self.reminders,
        )
        self.subscribers = {s.name: s for s in build_reminders_subscribers(self.deps)}

    def going(self, user_id: UUID) -> None:
        self.memberships.set_relation(self.event_id, user_id, ViewerRelation.GOING)

    def left(self, user_id: UUID) -> None:
        self.memberships.set_relation(self.event_id, user_id, ViewerRelation.NONE)

    def move(self, start: Any) -> None:
        self.facts = self.events.add(
            replace(self.facts, start_at=start, end_at=start + timedelta(hours=2))
        )

    def run(self, name: str, envelope: EventEnvelope) -> None:
        asyncio.run(self.subscribers[name].handle(envelope, None))  # type: ignore[arg-type]

    def joined(self, user_id: UUID) -> None:
        self.run(
            "plans.schedule_reminders_on_participation_joined",
            joined(participation(self.event_id, user_id)),
        )

    def ended(self, user_id: UUID) -> None:
        self.run(
            "plans.cancel_reminders_on_participation_ended",
            ended(participation(self.event_id, user_id)),
        )

    def event(self, name: str, subscriber: str, payload: dict[str, Any]) -> None:
        self.run(
            subscriber,
            EventEnvelope(
                outbox_id=uuid4(),
                name=name,
                version=2,
                occurred_at=NOW,
                aggregate_type="event",
                aggregate_id=self.event_id,
                aggregate_seq=5,
                payload={"event_id": str(self.event_id), **payload},
            ),
        )

    def changed(self) -> None:
        stale = PAYLOAD_START.isoformat()
        self.event(
            "events.event.changed",
            "plans.reschedule_reminders_on_event_changed",
            {
                "organizer_id": str(self.facts.organizer_id),
                "changed_fields": ["start_at"],
                "old": {"start_at": stale},
                "new": {"start_at": stale},
                "schedule_or_place_changed": True,
                "joined_user_ids": [],
                "waitlisted_user_ids": [],
                "changed_at": NOW.isoformat(),
            },
        )

    def published(self, *, is_resume: bool) -> None:
        self.event(
            "events.event.published",
            "plans.reschedule_reminders_on_event_resumed",
            {
                "organizer_id": str(self.facts.organizer_id),
                "start_at": PAYLOAD_START.isoformat(),
                "is_resume": is_resume,
                "via": "restored",
            },
        )

    def cancelled(self) -> None:
        self.event(
            "events.event.cancelled",
            "plans.cancel_reminders_on_event_cancelled",
            {"organizer_id": str(self.facts.organizer_id), "cancelled_at": NOW.isoformat()},
        )

    def of(self, user_id: UUID) -> dict[ReminderKind, PlanReminder]:
        rows = self.reminders.of(user_id, self.event_id)
        return {row.kind: row for row in rows if row.status is ReminderStatus.SCHEDULED}


def test_the_group_subscribes_to_the_reminder_events_with_their_versions() -> None:
    world = _World()

    assert {(s.name, s.event_name, s.event_version) for s in world.subscribers.values()} == {
        (
            "plans.schedule_reminders_on_participation_joined",
            "participations.participation.joined",
            1,
        ),
        (
            "plans.cancel_reminders_on_participation_ended",
            "participations.participation.ended",
            1,
        ),
        ("plans.reschedule_reminders_on_event_changed", "events.event.changed", 2),
        ("plans.reschedule_reminders_on_event_resumed", "events.event.published", 2),
        ("plans.cancel_reminders_on_event_cancelled", "events.event.cancelled", 2),
        ("plans.erase_reminders_on_user_deleted", "users.user.deleted", 2),
    }
    names = {s.name for s in build_plans_subscribers(world.deps)}
    assert set(world.subscribers) <= names


def test_a_join_schedules_r24_and_r2_from_the_event_reader_start_and_requests_each() -> None:
    world = _World()
    user_id = uuid4()
    world.going(user_id)

    world.joined(user_id)

    rows = world.of(user_id)
    assert {kind: row.fire_at for kind, row in rows.items()} == {
        ReminderKind.R24: START - timedelta(hours=24),
        ReminderKind.R2: START - timedelta(hours=2),
    }
    assert all(row.created_at == NOW and row.job_id is None for row in rows.values())
    assert world.outbox.requests == [
        send_reminder_request(rows[ReminderKind.R24].id, rows[ReminderKind.R24].fire_at),
        send_reminder_request(rows[ReminderKind.R2].id, rows[ReminderKind.R2].fire_at),
    ]
    assert world.items.event_locks == [world.event_id]
    assert world.reminders.locked == [(user_id, world.event_id)]
    assert world.clock.calls == 1
    assert world.outbox.events == []


def test_a_join_less_than_24_hours_before_the_start_gets_only_r2() -> None:
    world = _World(start=NOW + timedelta(hours=10))
    user_id = uuid4()
    world.going(user_id)

    world.joined(user_id)

    assert set(world.of(user_id)) == {ReminderKind.R2}
    assert len(world.outbox.requests) == 1


def test_a_join_less_than_two_hours_before_the_start_gets_none() -> None:
    world = _World(start=NOW + timedelta(hours=1))
    user_id = uuid4()
    world.going(user_id)

    world.joined(user_id)

    assert world.reminders.rows == {}
    assert world.outbox.requests == []


def test_a_join_is_skipped_for_a_user_no_longer_going_erased_or_the_organizer() -> None:
    world = _World()
    left, erased = uuid4(), uuid4()
    world.left(left)
    world.going(erased)
    world.accounts.erased.add(erased)
    world.going(world.facts.organizer_id)

    world.joined(left)
    world.joined(erased)
    world.joined(world.facts.organizer_id)

    assert world.reminders.rows == {}
    assert world.outbox.requests == []


def test_a_join_is_skipped_for_a_cancelled_or_unknown_event() -> None:
    cancelled = _World(state="cancelled")
    user_id = uuid4()
    cancelled.going(user_id)
    cancelled.joined(user_id)

    unknown = _World()
    unknown.events.events.clear()
    unknown.going(user_id)
    unknown.joined(user_id)

    assert cancelled.reminders.rows == unknown.reminders.rows == {}
    assert cancelled.outbox.requests == unknown.outbox.requests == []


def test_a_join_of_a_frozen_event_schedules_reminders_that_no_op_until_resume() -> None:
    world = _World(state="hidden")
    user_id = uuid4()
    world.going(user_id)

    world.joined(user_id)

    assert set(world.of(user_id)) == {ReminderKind.R24, ReminderKind.R2}


def test_a_second_join_delivery_writes_and_requests_nothing() -> None:
    world = _World()
    user_id = uuid4()
    world.going(user_id)
    world.joined(user_id)
    rows = dict(world.reminders.rows)

    world.joined(user_id)

    assert world.reminders.rows == rows
    assert len(world.outbox.requests) == 2


def test_a_rejoin_keeps_a_sent_kind_sent_and_schedules_the_cancelled_one_again() -> None:
    world = _World()
    user_id = uuid4()
    sent = make_reminder(
        user_id=user_id, event_id=world.event_id, kind=ReminderKind.R24, status=ReminderStatus.SENT
    )
    cancelled = make_reminder(
        user_id=user_id,
        event_id=world.event_id,
        kind=ReminderKind.R2,
        status=ReminderStatus.CANCELLED,
    )
    world.reminders = InMemoryPlanReminderRepository(sent, cancelled)
    world.going(user_id)

    world.joined(user_id)

    assert world.reminders.rows[sent.id] == sent
    assert world.reminders.rows[cancelled.id] == cancelled
    assert set(world.of(user_id)) == {ReminderKind.R2}


def test_a_moved_start_reschedules_from_the_event_reader_and_requests_a_new_run() -> None:
    world = _World()
    user_id = uuid4()
    world.going(user_id)
    world.joined(user_id)
    before = world.of(user_id)
    moved = START + timedelta(hours=2)
    world.move(moved)
    world.outbox.requests.clear()

    world.changed()

    after = world.of(user_id)
    for kind, offset in ((ReminderKind.R24, 24), (ReminderKind.R2, 2)):
        assert after[kind] == replace(
            before[kind], fire_at=moved - timedelta(hours=offset), rescheduled_at=NOW
        )
    assert world.outbox.requests == [
        send_reminder_request(after[ReminderKind.R24].id, moved - timedelta(hours=24)),
        send_reminder_request(after[ReminderKind.R2].id, moved - timedelta(hours=2)),
    ]
    assert (
        world.outbox.requests[0].queueing_lock
        != send_reminder_request(
            before[ReminderKind.R24].id, before[ReminderKind.R24].fire_at
        ).queueing_lock
    )


def test_a_change_that_keeps_the_start_writes_and_requests_nothing() -> None:
    world = _World()
    user_id = uuid4()
    world.going(user_id)
    world.joined(user_id)
    rows = dict(world.reminders.rows)
    world.outbox.requests.clear()

    world.changed()

    assert world.reminders.rows == rows
    assert world.outbox.requests == []


def test_a_start_moved_closer_cancels_the_r24_whose_time_passed() -> None:
    world = _World()
    user_id = uuid4()
    world.going(user_id)
    world.joined(user_id)
    r24 = world.of(user_id)[ReminderKind.R24]
    world.move(NOW + timedelta(hours=5))

    world.changed()

    assert world.reminders.rows[r24.id] == replace(
        r24, status=ReminderStatus.CANCELLED, cancelled_at=NOW
    )
    assert world.of(user_id)[ReminderKind.R2].fire_at == NOW + timedelta(hours=3)


def test_a_start_moved_later_schedules_the_r24_a_late_join_did_not_get() -> None:
    world = _World(start=NOW + timedelta(hours=10))
    user_id = uuid4()
    world.going(user_id)
    world.joined(user_id)
    world.move(START)

    world.changed()

    assert {kind: row.fire_at for kind, row in world.of(user_id).items()} == {
        ReminderKind.R24: START - timedelta(hours=24),
        ReminderKind.R2: START - timedelta(hours=2),
    }


def test_a_change_reaches_only_going_users_that_are_not_erased_or_the_organizer() -> None:
    world = _World()
    going, erased = uuid4(), uuid4()
    for user_id in (going, erased, world.facts.organizer_id):
        world.going(user_id)
    world.memberships.set_relation(world.event_id, uuid4(), ViewerRelation.WAITLISTED)
    world.accounts.erased.add(erased)

    world.changed()

    assert {row.user_id for row in world.reminders.rows.values()} == {going}
    assert world.clock.calls == 1


def test_a_change_of_a_cancelled_event_writes_nothing() -> None:
    world = _World(state="cancelled")
    world.going(uuid4())

    world.changed()

    assert world.reminders.rows == {}


def test_a_resume_requests_unchanged_reminders_again_and_a_first_publication_nothing() -> None:
    world = _World()
    user_id = uuid4()
    world.going(user_id)
    world.joined(user_id)
    rows = dict(world.reminders.rows)
    first = list(world.outbox.requests)
    world.outbox.requests.clear()

    world.published(is_resume=False)
    assert world.outbox.requests == []

    world.published(is_resume=True)

    assert world.reminders.rows == rows
    assert world.outbox.requests == first


def test_a_leave_cancels_the_scheduled_reminders_and_keeps_a_sent_one() -> None:
    world = _World()
    user_id = uuid4()
    other = uuid4()
    world.going(user_id)
    world.going(other)
    world.joined(user_id)
    world.joined(other)
    sent = make_reminder(user_id=user_id, event_id=world.event_id, status=ReminderStatus.SENT)
    world.reminders.rows[sent.id] = sent
    world.left(user_id)

    world.ended(user_id)

    assert world.of(user_id) == {}
    assert world.reminders.rows[sent.id] == sent
    assert all(
        row.cancelled_at == NOW
        for row in world.reminders.of(user_id, world.event_id)
        if row.status is ReminderStatus.CANCELLED
    )
    assert set(world.of(other)) == {ReminderKind.R24, ReminderKind.R2}


def test_the_end_of_an_earlier_participation_keeps_the_reminders_of_a_rejoin() -> None:
    world = _World()
    user_id = uuid4()
    world.going(user_id)
    world.joined(user_id)

    world.ended(user_id)

    assert set(world.of(user_id)) == {ReminderKind.R24, ReminderKind.R2}


def test_a_cancellation_cancels_every_scheduled_reminder_of_the_event_only() -> None:
    world = _World()
    users = [uuid4(), uuid4()]
    for user_id in users:
        world.going(user_id)
        world.joined(user_id)
    elsewhere = make_reminder(user_id=users[0])
    world.reminders.rows[elsewhere.id] = elsewhere

    world.cancelled()

    assert all(world.of(user_id) == {} for user_id in users)
    assert world.reminders.rows[elsewhere.id] == elsewhere
    assert world.items.event_locks[-1] == world.event_id


def test_a_cancelled_event_is_not_scheduled_again_by_a_later_join_delivery() -> None:
    world = _World()
    user_id = uuid4()
    world.going(user_id)
    world.cancelled()
    world.facts = world.events.add(replace(world.facts, state="cancelled", cancelled_at=NOW))

    world.joined(user_id)

    assert world.reminders.rows == {}


def test_a_users_deletion_deletes_every_reminder_of_the_user_only() -> None:
    world = _World()
    user_id, other = uuid4(), uuid4()
    own = [
        make_reminder(user_id=user_id),
        make_reminder(user_id=user_id, status=ReminderStatus.SENT),
        make_reminder(user_id=user_id, status=ReminderStatus.CANCELLED),
    ]
    kept = make_reminder(user_id=other)
    world.reminders = InMemoryPlanReminderRepository(*own, kept)

    world.run(
        "plans.erase_reminders_on_user_deleted",
        EventEnvelope(
            outbox_id=uuid4(),
            name="users.user.deleted",
            version=2,
            occurred_at=NOW,
            aggregate_type="user",
            aggregate_id=user_id,
            aggregate_seq=1,
            payload={
                "user_id": str(user_id),
                "deleted_at": NOW.isoformat(),
                "held_scopes": [
                    {"hold_id": str(uuid4()), "module": "media", "object_type": "media_object"}
                ],
            },
        ),
    )

    assert list(world.reminders.rows.values()) == [kept]
