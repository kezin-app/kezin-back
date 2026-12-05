"""Organizer-side projection and erasure cleanup (story 18-3; BRQ-08 S1 step 1, A3, AC1;
`plans.md` §6.2; AD-16 T1-T4, T8, T12). Payloads follow `_events.md` and arrive as JSON text, as
the worker hands them over; the producer-consumer run is in the integration suite."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.subscribers import build_plans_subscribers
from app.modules.plans.application.subscribers.events import build_events_subscribers
from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole
from tests.plans.fakes import (
    NOW,
    FakeAccountReader,
    FakeEventReader,
    FakeMembershipReader,
    InMemoryPlanItemRepository,
    InMemoryPlanReminderRepository,
    RecordingOutbox,
    make_event_facts,
    make_plan_item,
)

LATER = NOW + timedelta(minutes=5)


class _World:
    def __init__(self) -> None:
        self.items = InMemoryPlanItemRepository()
        self.accounts = FakeAccountReader()
        self.events = FakeEventReader()
        self.deps = PlansDeps(
            items_for=lambda _session: self.items,
            accounts_for=lambda _session: self.accounts,
            events_for=lambda _session: self.events,
            memberships_for=lambda _session: FakeMembershipReader(),
            outbox_for=lambda _session: RecordingOutbox(),
            clock=lambda: LATER,
            reminders_for=lambda _session: InMemoryPlanReminderRepository(),
        )
        self.subscribers = {s.event_name: s for s in build_events_subscribers(self.deps)}

    def deliver(self, name: str, payload: dict[str, Any], *, seq: int = 1) -> None:
        subscriber: Subscriber = self.subscribers[name]
        envelope = EventEnvelope(
            outbox_id=uuid4(),
            name=name,
            version=subscriber.event_version,
            occurred_at=NOW,
            aggregate_type=name.split(".")[1],
            aggregate_id=UUID(str(payload.get("event_id", payload.get("user_id")))),
            aggregate_seq=seq,
            payload=payload,
        )
        asyncio.run(subscriber.handle(envelope, None))  # type: ignore[arg-type]


def _text(value: object) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _published(event_id: UUID, organizer_id: UUID, *, is_resume: bool = False) -> dict[str, Any]:
    """`events.event.published` v2; the payload times are a stale copy on purpose."""
    stale = NOW - timedelta(days=30)
    return {
        "event_id": str(event_id),
        "organizer_id": str(organizer_id),
        "type": "public",
        "occurred_at": _text(NOW),
        "title": "Board games night",
        "category_id": str(uuid4()),
        "city_id": str(uuid4()),
        "start_at": _text(stale),
        "end_at": _text(stale + timedelta(hours=2)),
        "capacity": 10,
        "published_at": _text(NOW),
        "via": "direct",
        "is_resume": is_resume,
        "review_round": 0,
        "post_review_flagged": False,
    }


def _review_requested(event_id: UUID, organizer_id: UUID) -> dict[str, Any]:
    return {
        "event_id": str(event_id),
        "organizer_id": str(organizer_id),
        "type": "public",
        "occurred_at": _text(NOW),
        "title": "Board games night",
        "reasons": ["new_organizer"],
        "review_round": 1,
        "is_resume": False,
        "requested_at": _text(NOW),
        "target_due_at": _text(NOW + timedelta(hours=12)),
        "due_at": _text(NOW + timedelta(hours=24)),
        "always_review": False,
    }


def _review_declined(event_id: UUID, organizer_id: UUID) -> dict[str, Any]:
    return {
        "event_id": str(event_id),
        "organizer_id": str(organizer_id),
        "type": "public",
        "occurred_at": _text(NOW),
        "reason": "Fix the description",
        "rule_code": None,
        "actor_id": str(uuid4()),
        "case_id": None,
    }


def _deleted(event_id: UUID, organizer_id: UUID) -> dict[str, Any]:
    return {
        "event_id": str(event_id),
        "organizer_id": str(organizer_id),
        "type": "public",
        "occurred_at": _text(NOW),
        "deleted_at": _text(NOW),
    }


def _changed(event_id: UUID, organizer_id: UUID, fields: list[str]) -> dict[str, Any]:
    stale = NOW - timedelta(days=30)
    return {
        "event_id": str(event_id),
        "organizer_id": str(organizer_id),
        "type": "public",
        "occurred_at": _text(NOW),
        "changed_fields": fields,
        "old": {"start_at": _text(stale)},
        "new": {"start_at": _text(stale + timedelta(hours=1))},
        "schedule_or_place_changed": True,
        "capacity_old": 10,
        "capacity_new": 10,
        "joined_user_ids": [],
        "waitlisted_user_ids": [],
        "changed_at": _text(NOW),
    }


def _cancelled(event_id: UUID, organizer_id: UUID) -> dict[str, Any]:
    return {
        "event_id": str(event_id),
        "organizer_id": str(organizer_id),
        "type": "public",
        "occurred_at": _text(NOW),
        "previous_state": "published",
        "reason_code": "organizer_cancelled",
        "reason_text": None,
        "cancelled_by": "organizer",
        "counted_in_reputation": True,
        "start_at": _text(NOW + timedelta(days=2)),
        "joined_user_ids": [],
        "waitlisted_user_ids": [],
        "cancelled_at": _text(NOW),
    }


def _user_deleted(user_id: UUID) -> dict[str, Any]:
    """`users.user.deleted` v2 with held scopes of other modules, as users emits it."""
    return {
        "user_id": str(user_id),
        "deleted_at": _text(NOW),
        "held_scopes": [
            {
                "hold_id": str(uuid4()),
                "module": "media",
                "object_type": "media_object",
                "object_ids": [str(uuid4())],
            },
            {
                "hold_id": str(uuid4()),
                "module": "chats",
                "object_type": "chat_message",
                "object_ids": [],
            },
        ],
    }


def test_the_plans_subscribers_include_the_organizer_side_reactions_once() -> None:
    world = _World()
    names = [s.name for s in build_plans_subscribers(world.deps)]
    assert set(names) >= {
        "plans.organizer_item_on_event_published",
        "plans.organizer_item_on_event_review_requested",
        "plans.organizer_item_on_event_review_declined",
        "plans.delete_organizer_item_on_event_deleted",
        "plans.refresh_item_times_on_event_changed",
        "plans.mark_items_cancelled_on_event_cancelled",
        "plans.erase_items_on_user_deleted",
    }
    assert len(names) == len(set(names))
    assert {(s.event_name, s.event_version) for s in build_events_subscribers(world.deps)} == {
        ("events.event.published", 2),
        ("events.event.review_requested", 2),
        ("events.event.review_declined", 1),
        ("events.event.deleted", 1),
        ("events.event.changed", 2),
        ("events.event.cancelled", 2),
        ("users.user.deleted", 2),
    }


def test_a_frozen_event_keeps_its_items_because_hiding_and_unpublishing_have_no_subscriber() -> (
    None
):
    world = _World()
    events = {s.event_name for s in build_plans_subscribers(world.deps)}
    assert "events.event.hidden" not in events
    assert "events.event.unpublished" not in events


def test_publication_creates_the_organizer_item_with_times_from_the_event_reader() -> None:
    world = _World()
    facts = world.events.add(make_event_facts())

    world.deliver("events.event.published", _published(facts.event_id, facts.organizer_id), seq=3)

    item = asyncio.run(world.items.get(facts.organizer_id, facts.event_id, PlanItemRole.ORGANIZER))
    assert item is not None
    assert item.relation == PlanItemRelation.ORGANIZING
    assert (item.start_at, item.end_at) == (facts.start_at, facts.end_at)
    assert item.participation_id is None
    assert item.cancelled_at is None
    assert item.source_aggregate_seq == 3
    assert item.updated_at == LATER


def test_review_requested_declined_and_published_keep_one_organizer_item() -> None:
    world = _World()
    facts = world.events.add(make_event_facts(state="under_review"))
    event_id, organizer_id = facts.event_id, facts.organizer_id

    world.deliver("events.event.review_requested", _review_requested(event_id, organizer_id), seq=1)
    first = asyncio.run(world.items.get(organizer_id, event_id, PlanItemRole.ORGANIZER))
    world.deliver("events.event.review_declined", _review_declined(event_id, organizer_id), seq=2)
    returned = asyncio.run(world.items.get(organizer_id, event_id, PlanItemRole.ORGANIZER))
    world.deliver("events.event.review_requested", _review_requested(event_id, organizer_id), seq=3)
    world.deliver("events.event.published", _published(event_id, organizer_id), seq=4)

    final = asyncio.run(world.items.get(organizer_id, event_id, PlanItemRole.ORGANIZER))
    assert first is not None and returned is not None and final is not None
    assert returned.relation == PlanItemRelation.ORGANIZING
    assert returned.source_aggregate_seq == 2
    assert final.id == first.id
    assert final.source_aggregate_seq == 4
    assert len(world.items.rows) == 1


def test_an_event_not_newer_than_the_item_is_ignored() -> None:
    world = _World()
    facts = world.events.add(make_event_facts())
    existing = make_plan_item(
        user_id=facts.organizer_id,
        event_id=facts.event_id,
        role=PlanItemRole.ORGANIZER,
        relation=PlanItemRelation.ORGANIZING,
        start_at=NOW + timedelta(days=9),
        source_aggregate_seq=5,
    )
    world.items.rows[(facts.organizer_id, facts.event_id, PlanItemRole.ORGANIZER)] = existing

    world.deliver("events.event.published", _published(facts.event_id, facts.organizer_id), seq=5)
    world.deliver(
        "events.event.review_declined", _review_declined(facts.event_id, facts.organizer_id), seq=4
    )
    world.deliver("events.event.deleted", _deleted(facts.event_id, facts.organizer_id), seq=5)

    assert list(world.items.rows.values()) == [existing]


def test_an_erased_organizer_or_an_unknown_event_gets_no_item() -> None:
    world = _World()
    facts = world.events.add(make_event_facts())
    world.accounts.erased.add(facts.organizer_id)

    world.deliver("events.event.published", _published(facts.event_id, facts.organizer_id))
    world.deliver("events.event.published", _published(uuid4(), uuid4()))

    assert world.items.rows == {}


def test_a_resume_refreshes_the_organizer_item_and_keeps_participant_items() -> None:
    world = _World()
    facts = world.events.add(make_event_facts())
    organizer = make_plan_item(
        user_id=facts.organizer_id,
        event_id=facts.event_id,
        role=PlanItemRole.ORGANIZER,
        relation=PlanItemRelation.ORGANIZING,
        start_at=NOW + timedelta(days=9),
        source_aggregate_seq=2,
    )
    participant = make_plan_item(event_id=facts.event_id, start_at=facts.start_at)
    for item in (organizer, participant):
        world.items.rows[(item.user_id, item.event_id, item.role)] = item

    world.deliver(
        "events.event.review_requested",
        {**_review_requested(facts.event_id, facts.organizer_id), "is_resume": True},
        seq=3,
    )
    world.deliver(
        "events.event.published",
        _published(facts.event_id, facts.organizer_id, is_resume=True),
        seq=4,
    )

    refreshed = world.items.rows[(facts.organizer_id, facts.event_id, PlanItemRole.ORGANIZER)]
    assert refreshed.id == organizer.id
    assert (refreshed.start_at, refreshed.end_at) == (facts.start_at, facts.end_at)
    assert refreshed.source_aggregate_seq == 4
    assert world.items.rows[(participant.user_id, facts.event_id, participant.role)] == participant


def test_a_new_organizer_item_takes_the_cancellation_and_an_existing_one_keeps_its_own() -> None:
    world = _World()
    cancelled = world.events.add(make_event_facts(state="cancelled", cancelled_at=NOW))
    world.deliver(
        "events.event.published", _published(cancelled.event_id, cancelled.organizer_id), seq=1
    )
    created = world.items.rows[(cancelled.organizer_id, cancelled.event_id, PlanItemRole.ORGANIZER)]
    assert created.cancelled_at == NOW

    other = world.events.add(make_event_facts())
    earlier = NOW - timedelta(hours=1)
    world.items.rows[(other.organizer_id, other.event_id, PlanItemRole.ORGANIZER)] = make_plan_item(
        user_id=other.organizer_id,
        event_id=other.event_id,
        role=PlanItemRole.ORGANIZER,
        relation=PlanItemRelation.ORGANIZING,
        cancelled_at=earlier,
    )
    world.deliver("events.event.published", _published(other.event_id, other.organizer_id), seq=2)
    kept = world.items.rows[(other.organizer_id, other.event_id, PlanItemRole.ORGANIZER)]
    assert kept.cancelled_at == earlier


def test_deletion_removes_only_the_organizer_item() -> None:
    world = _World()
    facts = world.events.add(make_event_facts(state="draft"))
    world.deliver(
        "events.event.review_requested", _review_requested(facts.event_id, facts.organizer_id)
    )
    participant = make_plan_item(event_id=facts.event_id, relation=PlanItemRelation.PENDING)
    world.items.rows[(participant.user_id, facts.event_id, participant.role)] = participant

    world.deliver("events.event.deleted", _deleted(facts.event_id, facts.organizer_id), seq=2)
    world.deliver("events.event.deleted", _deleted(uuid4(), uuid4()), seq=9)

    assert list(world.items.rows.values()) == [participant]


def test_a_change_refreshes_every_item_from_the_event_reader_and_not_the_payload() -> None:
    world = _World()
    facts = world.events.add(make_event_facts())
    items = [
        make_plan_item(
            user_id=facts.organizer_id,
            event_id=facts.event_id,
            role=PlanItemRole.ORGANIZER,
            relation=PlanItemRelation.ORGANIZING,
            start_at=facts.start_at,
            source_aggregate_seq=2,
        ),
        make_plan_item(event_id=facts.event_id, start_at=facts.start_at, source_aggregate_seq=7),
        make_plan_item(
            event_id=facts.event_id,
            relation=PlanItemRelation.WAITLISTED,
            start_at=facts.start_at,
            source_aggregate_seq=1,
        ),
    ]
    untouched = make_plan_item(start_at=facts.start_at)
    for item in (*items, untouched):
        world.items.rows[(item.user_id, item.event_id, item.role)] = item
    moved = world.events.add(replace(facts, start_at=facts.start_at + timedelta(hours=3)))
    moved = world.events.add(replace(moved, end_at=moved.start_at + timedelta(hours=4)))

    world.deliver(
        "events.event.changed", _changed(facts.event_id, facts.organizer_id, ["start_at"]), seq=5
    )

    for item in items:
        refreshed = world.items.rows[(item.user_id, item.event_id, item.role)]
        assert (refreshed.start_at, refreshed.end_at) == (moved.start_at, moved.end_at)
        assert refreshed.source_aggregate_seq == item.source_aggregate_seq
        assert refreshed.updated_at == LATER
    assert world.items.rows[(untouched.user_id, untouched.event_id, untouched.role)] == untouched


def test_a_change_without_a_time_change_writes_nothing() -> None:
    world = _World()
    facts = world.events.add(make_event_facts())
    item = make_plan_item(event_id=facts.event_id, start_at=facts.start_at)
    world.items.rows[(item.user_id, item.event_id, item.role)] = item

    world.deliver(
        "events.event.changed",
        _changed(facts.event_id, facts.organizer_id, ["location_text"]),
        seq=2,
    )
    world.deliver("events.event.changed", _changed(uuid4(), uuid4(), ["start_at"]), seq=2)

    assert world.items.rows[(item.user_id, item.event_id, item.role)] == item


def test_a_cancellation_marks_every_item_of_the_event_and_keeps_an_earlier_mark() -> None:
    world = _World()
    event_id = uuid4()
    organizer = make_plan_item(
        event_id=event_id, role=PlanItemRole.ORGANIZER, relation=PlanItemRelation.ORGANIZING
    )
    going = make_plan_item(event_id=event_id)
    earlier = NOW - timedelta(hours=1)
    marked = make_plan_item(event_id=event_id, cancelled_at=earlier)
    other = make_plan_item()
    for item in (organizer, going, marked, other):
        world.items.rows[(item.user_id, item.event_id, item.role)] = item

    world.deliver("events.event.cancelled", _cancelled(event_id, organizer.user_id), seq=4)

    rows = world.items.rows
    assert rows[(organizer.user_id, event_id, organizer.role)].cancelled_at == NOW
    assert rows[(going.user_id, event_id, going.role)].cancelled_at == NOW
    assert rows[(going.user_id, event_id, going.role)].relation == PlanItemRelation.GOING
    assert rows[(marked.user_id, event_id, marked.role)] == marked
    assert rows[(other.user_id, other.event_id, other.role)] == other


def test_user_deletion_removes_every_item_of_the_user_despite_other_modules_held_scopes() -> None:
    world = _World()
    user_id = uuid4()
    own = [
        make_plan_item(user_id=user_id),
        make_plan_item(user_id=user_id, relation=PlanItemRelation.WAITLISTED),
        make_plan_item(
            user_id=user_id, role=PlanItemRole.ORGANIZER, relation=PlanItemRelation.ORGANIZING
        ),
    ]
    other = make_plan_item(event_id=own[0].event_id)
    for item in (*own, other):
        world.items.rows[(item.user_id, item.event_id, item.role)] = item

    world.deliver("users.user.deleted", _user_deleted(user_id))

    assert list(world.items.rows.values()) == [other]


def test_the_organizer_upsert_change_and_cancellation_take_the_event_lock() -> None:
    world = _World()
    facts = world.events.add(make_event_facts())

    world.deliver("events.event.published", _published(facts.event_id, facts.organizer_id))
    world.deliver(
        "events.event.changed", _changed(facts.event_id, facts.organizer_id, ["start_at"]), seq=2
    )
    world.deliver("events.event.cancelled", _cancelled(facts.event_id, facts.organizer_id), seq=3)

    assert world.items.event_locks == [facts.event_id] * 3


def test_an_organizer_item_without_a_cancellation_takes_it_from_the_event_reader() -> None:
    world = _World()
    facts = world.events.add(make_event_facts(state="cancelled", cancelled_at=NOW))
    world.items.rows[(facts.organizer_id, facts.event_id, PlanItemRole.ORGANIZER)] = make_plan_item(
        user_id=facts.organizer_id,
        event_id=facts.event_id,
        role=PlanItemRole.ORGANIZER,
        relation=PlanItemRelation.ORGANIZING,
        source_aggregate_seq=1,
    )

    world.deliver("events.event.published", _published(facts.event_id, facts.organizer_id), seq=2)

    item = world.items.rows[(facts.organizer_id, facts.event_id, PlanItemRole.ORGANIZER)]
    assert item.cancelled_at == NOW
