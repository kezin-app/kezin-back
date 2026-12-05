"""Participant-side projection of My events (story 18-2; CAP-3; BRQ-08 S1 step 1, A4, A10, AC1,
AC6, AC13; `plans.md` §2, §6.2; D-PLN-20).

Deliveries carry the producer's payloads (`tests/plans/participations_events.py`) and go through
the subscribers `build_participations_subscribers` returns, with full-Protocol doubles."""

import asyncio
from collections.abc import Coroutine
from datetime import timedelta
from typing import Any, TypeVar
from uuid import UUID, uuid4

import pytest

from app.common.contracts import participations_events as participations
from app.common.contracts.event_membership import ViewerRelation
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.participations.domain.enums import EndReason, JoinPath, ParticipationStatus
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.subscribers.participations import (
    WAITLIST_JOINED,
    WAITLIST_LEFT,
    build_participations_subscribers,
)
from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole
from tests.plans import participations_events as events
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

T = TypeVar("T")
SESSION: Any = object()


def _run(coroutine: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coroutine)


class _Inbox:
    def __init__(self) -> None:
        self.seen: set[tuple[str, UUID]] = set()

    async def record(self, subscriber: str, outbox_id: UUID) -> bool:
        key = (subscriber, outbox_id)
        if key in self.seen:
            return False
        self.seen.add(key)
        return True


class _CountingMembershipReader(FakeMembershipReader):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def get_user_relations(self, user_id, event_ids):  # type: ignore[no-untyped-def]
        self.calls += 1
        return await super().get_user_relations(user_id, event_ids)


class _World:
    def __init__(self) -> None:
        self.user_id = uuid4()
        self.facts = make_event_facts()
        self.event_id = self.facts.event_id
        self.events = FakeEventReader(self.facts)
        self.memberships = _CountingMembershipReader()
        self.accounts = FakeAccountReader()
        self.items = InMemoryPlanItemRepository()
        self.inbox = _Inbox()
        deps = PlansDeps(
            items_for=lambda _session: self.items,
            accounts_for=lambda _session: self.accounts,
            events_for=lambda _session: self.events,
            memberships_for=lambda _session: self.memberships,
            outbox_for=lambda _session: RecordingOutbox(),
            clock=lambda: NOW,
            reminders_for=lambda _session: InMemoryPlanReminderRepository(),
        )
        self.subscribers: dict[tuple[str, int], Subscriber] = {
            (s.event_name, s.event_version): s for s in build_participations_subscribers(deps)
        }

    def now(self, relation: ViewerRelation, participation_id: UUID | None = None) -> None:
        """Set the user's live relation, as participations reports it after the event."""
        self.memberships.set_relation(
            self.event_id, self.user_id, relation, participation_id=participation_id
        )

    def deliver(self, envelope: EventEnvelope) -> bool:
        subscriber = self.subscribers[(envelope.name, envelope.version)]
        return _run(subscriber.deliver(envelope, SESSION, self.inbox))

    def item(self) -> PlanItem | None:
        return self.items.rows.get((self.user_id, self.event_id, PlanItemRole.PARTICIPANT))

    def request(self) -> Any:
        return events.participation(
            self.event_id,
            self.user_id,
            status=ParticipationStatus.PENDING,
            join_path=JoinPath.APPROVAL,
        )

    def participation(self, participation_id: UUID | None = None) -> Any:
        return events.participation(self.event_id, self.user_id, participation_id=participation_id)

    def entry(self, request_id: UUID | None = None) -> Any:
        return events.waiting_entry(self.event_id, self.user_id, request_id=request_id)

    def store(self, **fields: Any) -> PlanItem:
        item = make_plan_item(user_id=self.user_id, event_id=self.event_id, **fields)
        self.items.rows[(self.user_id, self.event_id, PlanItemRole.PARTICIPANT)] = item
        return item


@pytest.fixture
def world() -> _World:
    return _World()


def test_the_module_subscribes_to_the_ten_participations_events(world: _World) -> None:
    assert set(world.subscribers) == {
        (participations.JOIN_REQUEST_CREATED, 1),
        (participations.JOIN_REQUEST_APPROVED, 2),
        (participations.JOIN_REQUEST_DECLINED, 1),
        (participations.JOIN_REQUEST_CANCELLED, 1),
        (participations.JOIN_REQUEST_EXPIRED, 1),
        (participations.PARTICIPATION_JOINED, 1),
        (participations.PARTICIPATION_ENDED, 1),
        (WAITLIST_JOINED, 1),
        (WAITLIST_LEFT, 1),
        (participations.WAITLIST_CLOSED, 2),
    }
    assert all(s.name.startswith("plans.participant_item_on_") for s in world.subscribers.values())


def test_a_join_request_creates_a_pending_item_with_the_event_times(world: _World) -> None:
    request = world.request()
    world.now(ViewerRelation.PENDING, request.id)

    world.deliver(events.request_created(request, seq=1))

    assert world.item() == PlanItem(
        id=world.item().id,  # type: ignore[union-attr]
        user_id=world.user_id,
        event_id=world.event_id,
        role=PlanItemRole.PARTICIPANT,
        relation=PlanItemRelation.PENDING,
        participation_id=request.id,
        start_at=world.facts.start_at,
        end_at=world.facts.end_at,
        cancelled_at=None,
        source_aggregate_seq=1,
        updated_at=NOW,
    )


def test_a_join_creates_a_going_item_whose_times_come_from_the_event_reader(
    world: _World,
) -> None:
    joined = world.participation()
    world.now(ViewerRelation.GOING, joined.id)

    world.deliver(events.joined(joined, seq=1))

    item = world.item()
    assert item is not None
    assert (item.relation, item.participation_id) == (PlanItemRelation.GOING, joined.id)
    assert (item.start_at, item.end_at) == (world.facts.start_at, world.facts.end_at)
    assert item.start_at != events.PAYLOAD_START


def test_an_approved_request_becomes_going_on_the_join_of_the_same_participation(
    world: _World,
) -> None:
    request = world.request()
    world.store(relation=PlanItemRelation.PENDING, participation_id=request.id)
    world.now(ViewerRelation.GOING, request.id)

    world.deliver(events.request_approved(request, outcome="going", seq=2))
    assert world.item().relation is PlanItemRelation.PENDING  # type: ignore[union-attr]

    world.deliver(events.joined(world.participation(request.id), seq=3))
    item = world.item()
    assert item is not None
    assert (item.relation, item.source_aggregate_seq) == (PlanItemRelation.GOING, 3)


def test_approve_while_full_makes_the_item_waitlisted(world: _World) -> None:
    request = world.request()
    world.store(relation=PlanItemRelation.PENDING, participation_id=request.id)
    world.now(ViewerRelation.WAITLISTED, request.id)

    world.deliver(events.request_approved(request, outcome="waitlisted", seq=2, entry_id=uuid4()))

    item = world.item()
    assert item is not None
    assert (item.relation, item.participation_id) == (PlanItemRelation.WAITLISTED, request.id)


@pytest.mark.parametrize(
    "ending", [events.request_declined, events.request_cancelled, events.request_expired]
)
def test_a_declined_cancelled_or_expired_request_deletes_the_item(
    world: _World, ending: Any
) -> None:
    request = world.request()
    world.store(relation=PlanItemRelation.PENDING, participation_id=request.id)

    world.deliver(ending(request, seq=2))

    assert world.item() is None


@pytest.mark.parametrize("reason", list(EndReason))
def test_an_ended_participation_deletes_the_item(world: _World, reason: EndReason) -> None:
    joined = world.participation()
    world.store(participation_id=joined.id)

    left = events.participation(
        world.event_id,
        world.user_id,
        participation_id=joined.id,
        status=ParticipationStatus.LEFT,
        end_reason=reason,
    )
    world.deliver(events.ended(left, seq=2))

    assert world.item() is None


def test_the_waitlist_adds_a_waitlisted_item_and_leaving_it_deletes_it(world: _World) -> None:
    entry = world.entry()
    world.now(ViewerRelation.WAITLISTED)

    world.deliver(events.waitlist_joined(entry, seq=1))
    item = world.item()
    assert item is not None
    assert (item.relation, item.participation_id) == (PlanItemRelation.WAITLISTED, None)

    world.now(ViewerRelation.NONE)
    world.deliver(events.waitlist_left(entry, seq=2))
    assert world.item() is None


@pytest.mark.parametrize("priority", [False, True])
def test_a_closed_waitlist_entry_deletes_the_item(world: _World, priority: bool) -> None:
    request_id = uuid4() if priority else None
    world.store(relation=PlanItemRelation.WAITLISTED, participation_id=request_id)

    world.deliver(events.waitlist_closed(world.entry(request_id), seq=2))

    assert world.item() is None


def test_a_redelivered_event_has_no_second_effect(world: _World) -> None:
    joined = world.participation()
    world.now(ViewerRelation.GOING, joined.id)
    delivery = events.joined(joined, seq=1)

    assert world.deliver(delivery) is True
    assert world.item() is not None
    world.items.rows.clear()

    assert world.deliver(delivery) is False
    assert world.item() is None


def test_a_replayed_event_of_the_same_participation_changes_nothing(world: _World) -> None:
    joined = world.participation()
    stored = world.store(participation_id=joined.id, source_aggregate_seq=3)
    world.now(ViewerRelation.GOING, joined.id)

    world.deliver(events.joined(joined, seq=3))

    assert world.item() == stored
    assert world.memberships.calls == 0


def test_an_older_aggregate_seq_of_the_same_aggregate_is_ignored(world: _World) -> None:
    request = world.request()
    stored = world.store(
        relation=PlanItemRelation.PENDING, participation_id=request.id, source_aggregate_seq=3
    )
    world.now(ViewerRelation.NONE)

    world.deliver(events.request_created(request, seq=1))
    world.deliver(events.request_declined(request, seq=2))

    assert world.item() == stored


def test_the_join_of_a_request_is_applied_although_its_seq_is_not_higher(
    world: _World,
) -> None:
    """`participation.*` has a sequence of its own, apart from the request's (D-PLN-20)."""
    request = world.request()
    world.store(
        relation=PlanItemRelation.PENDING, participation_id=request.id, source_aggregate_seq=2
    )
    world.now(ViewerRelation.GOING, request.id)

    world.deliver(events.joined(world.participation(request.id), seq=1))

    item = world.item()
    assert item is not None
    assert (item.relation, item.source_aggregate_seq) == (PlanItemRelation.GOING, 1)


def test_an_erased_user_gets_no_item(world: _World) -> None:
    joined = world.participation()
    world.now(ViewerRelation.GOING, joined.id)
    world.accounts.erased.add(world.user_id)

    assert world.deliver(events.joined(joined, seq=1)) is True

    assert world.item() is None
    assert world.memberships.calls == 0


def test_an_erased_user_keeps_no_delete_side_effect(world: _World) -> None:
    joined = world.participation()
    stored = world.store(participation_id=joined.id)
    world.accounts.erased.add(world.user_id)

    world.deliver(events.ended(joined, seq=2))

    # The erasure cleanup of `users.user.deleted` (story 18-3) removes the user's items.
    assert world.item() == stored


def test_a_waitlist_join_delivered_after_the_promotion_is_ignored(world: _World) -> None:
    entry = world.entry()
    promoted = world.participation()
    world.now(ViewerRelation.GOING, promoted.id)

    world.deliver(events.joined(promoted, seq=1))
    world.deliver(events.waitlist_joined(entry, seq=1))

    item = world.item()
    assert item is not None
    assert (item.relation, item.participation_id) == (PlanItemRelation.GOING, promoted.id)


def test_the_end_of_an_earlier_participation_does_not_delete_a_new_one(world: _World) -> None:
    earlier = world.participation()
    rejoined = world.participation()
    world.now(ViewerRelation.GOING, rejoined.id)

    world.deliver(events.joined(rejoined, seq=1))
    world.deliver(events.ended(earlier, seq=2))
    world.deliver(events.joined(earlier, seq=1))

    item = world.item()
    assert item is not None
    assert (item.relation, item.participation_id) == (PlanItemRelation.GOING, rejoined.id)


def test_leaving_and_joining_the_waitlist_in_either_order_keeps_the_waitlist(
    world: _World,
) -> None:
    joined = world.participation()
    entry = world.entry()
    world.store(participation_id=joined.id)
    world.now(ViewerRelation.WAITLISTED)

    world.deliver(events.waitlist_joined(entry, seq=1))
    world.deliver(events.ended(joined, seq=2))

    item = world.item()
    assert item is not None
    assert (item.relation, item.participation_id) == (PlanItemRelation.WAITLISTED, None)


def test_a_relation_that_is_no_longer_current_is_not_written(world: _World) -> None:
    request = world.request()
    world.now(ViewerRelation.NONE)

    world.deliver(events.request_created(request, seq=1))

    assert world.item() is None


def test_an_event_the_event_reader_no_longer_knows_gets_no_item(world: _World) -> None:
    joined = world.participation()
    world.now(ViewerRelation.GOING, joined.id)
    world.events.events.clear()

    world.deliver(events.joined(joined, seq=1))

    assert world.item() is None


def test_a_cancelled_event_keeps_its_cancellation_on_the_item(world: _World) -> None:
    joined = world.participation()
    world.now(ViewerRelation.GOING, joined.id)
    cancelled_at = NOW - timedelta(hours=1)
    world.events.add(
        make_event_facts(event_id=world.event_id, state="cancelled", cancelled_at=cancelled_at)
    )

    world.deliver(events.joined(joined, seq=1))

    assert world.item().cancelled_at == cancelled_at  # type: ignore[union-attr]


def test_an_existing_cancellation_is_kept_when_the_relation_changes(world: _World) -> None:
    request = world.request()
    cancelled_at = NOW - timedelta(hours=1)
    world.store(
        relation=PlanItemRelation.PENDING, participation_id=request.id, cancelled_at=cancelled_at
    )
    world.now(ViewerRelation.GOING, request.id)

    world.deliver(events.joined(world.participation(request.id), seq=3))

    item = world.item()
    assert item is not None
    assert (item.relation, item.cancelled_at) == (PlanItemRelation.GOING, cancelled_at)


def test_the_event_items_are_locked_before_the_row_is_read(world: _World) -> None:
    joined = world.participation()
    world.now(ViewerRelation.GOING, joined.id)

    world.deliver(events.joined(joined, seq=1))

    assert world.items.event_locks == [world.event_id]
    assert world.items.locked == [(world.user_id, world.event_id, PlanItemRole.PARTICIPANT)]
