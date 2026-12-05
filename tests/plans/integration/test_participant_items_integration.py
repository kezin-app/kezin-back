"""The participant-side projection over PostgreSQL (story 18-2; CAP-3; BRQ-08 S1 step 1, A4,
AC1, AC6; AD-4).

The events are emitted by the producer's builders through the real `OutboxStore`, so payloads,
JSON conversion and `aggregate_seq` are the ones the worker delivers; each delivery runs
`Subscriber.deliver` with the real inbox and item repository and commits as the worker does.
`EventReader`, `EventMembershipReader` and `AccountReader` are doubles (plans-design.md)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.event_membership import ViewerRelation
from app.common.events.envelope import DomainEvent, EventEnvelope
from app.core.dependencies import build_event_registry
from app.core.outbox.inbox import SqlAlchemyEventInbox
from app.core.outbox.models import EventInboxModel
from app.core.outbox.store import OutboxStore
from app.modules.participations.domain.enums import (
    EndReason,
    JoinPath,
    ParticipationStatus,
)
from app.modules.participations.domain.events import (
    join_request_approved_event,
    join_request_created_event,
    participation_ended_event,
    participation_joined_event,
)
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.subscribers.participations import (
    build_participations_subscribers,
)
from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_item_repository import (
    SqlAlchemyPlanItemRepository,
)
from tests.plans import participations_events as producer
from tests.plans.fakes import (
    NOW,
    FakeAccountReader,
    FakeEventReader,
    FakeMembershipReader,
    InMemoryPlanReminderRepository,
    RecordingOutbox,
    make_event_facts,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


class _Projection:
    def __init__(self, session_maker: SessionMaker) -> None:
        self.session_maker = session_maker
        self.user_id = uuid4()
        self.facts = make_event_facts()
        self.event_id = self.facts.event_id
        self.memberships = FakeMembershipReader()
        self.accounts = FakeAccountReader()
        events = FakeEventReader(self.facts)
        deps = PlansDeps(
            items_for=SqlAlchemyPlanItemRepository,
            accounts_for=lambda _session: self.accounts,
            events_for=lambda _session: events,
            memberships_for=lambda _session: self.memberships,
            outbox_for=lambda _session: RecordingOutbox(),
            clock=lambda: NOW,
            reminders_for=lambda _session: InMemoryPlanReminderRepository(),
        )
        self.subscribers = {
            (s.event_name, s.event_version): s for s in build_participations_subscribers(deps)
        }

    async def emit(self, event: DomainEvent) -> EventEnvelope:
        async with self.session_maker() as session:
            envelope = await OutboxStore(session, build_event_registry()).emit(event)
            await session.commit()
        return envelope

    async def deliver(self, envelope: EventEnvelope) -> bool:
        subscriber = self.subscribers[(envelope.name, envelope.version)]
        async with self.session_maker() as session:
            handled = await subscriber.deliver(envelope, session, SqlAlchemyEventInbox(session))
            await session.commit()
        return handled

    def now(self, relation: ViewerRelation, participation_id: UUID | None = None) -> None:
        self.memberships.set_relation(
            self.event_id, self.user_id, relation, participation_id=participation_id
        )

    async def item(self) -> PlanItem | None:
        async with self.session_maker() as session:
            return await SqlAlchemyPlanItemRepository(session).get(
                self.user_id, self.event_id, PlanItemRole.PARTICIPANT
            )

    async def inbox_rows(self, outbox_id: UUID) -> int:
        async with self.session_maker() as session:
            return int(
                await session.scalar(
                    select(func.count())
                    .select_from(EventInboxModel)
                    .where(EventInboxModel.outbox_id == outbox_id)
                )
                or 0
            )


@_async_test
async def test_a_request_becomes_going_then_disappears_on_leave(
    integration_session_maker: SessionMaker,
) -> None:
    world = _Projection(integration_session_maker)
    request = producer.participation(
        world.event_id,
        world.user_id,
        status=ParticipationStatus.PENDING,
        join_path=JoinPath.APPROVAL,
    )

    world.now(ViewerRelation.PENDING, request.id)
    created = await world.emit(
        join_request_created_event(
            request, event_title="Board games night", organizer_id=uuid4(), created_at=NOW
        )
    )
    await world.deliver(created)
    pending = await world.item()
    assert pending is not None
    assert (pending.relation, pending.participation_id, pending.source_aggregate_seq) == (
        PlanItemRelation.PENDING,
        request.id,
        created.aggregate_seq,
    )
    assert (pending.start_at, pending.end_at) == (world.facts.start_at, world.facts.end_at)

    world.now(ViewerRelation.GOING, request.id)
    approved = await world.emit(
        join_request_approved_event(
            request, outcome="going", waitlist_entry_id=None, decided_at=NOW
        )
    )
    joined = await world.emit(
        participation_joined_event(request, joined_at=NOW, event_start_at=producer.PAYLOAD_START)
    )
    # The request and the participation share the id but number their events apart.
    assert (created.aggregate_type, approved.aggregate_type) == ("join_request", "join_request")
    assert created.aggregate_seq < approved.aggregate_seq
    assert (joined.aggregate_type, joined.aggregate_id, joined.aggregate_seq) == (
        "participation",
        request.id,
        1,
    )
    await world.deliver(approved)
    assert await world.deliver(joined) is True
    assert await world.deliver(joined) is False
    assert await world.inbox_rows(joined.outbox_id) == 1
    going = await world.item()
    assert going is not None
    assert (going.id, going.relation, going.source_aggregate_seq) == (
        pending.id,
        PlanItemRelation.GOING,
        joined.aggregate_seq,
    )

    world.now(ViewerRelation.NONE)
    ended = await world.emit(
        participation_ended_event(
            producer.participation(
                world.event_id,
                world.user_id,
                participation_id=request.id,
                status=ParticipationStatus.LEFT,
                end_reason=EndReason.SELF,
            ),
            was_confirmed=False,
            after_organizer_change=False,
            ended_at=NOW,
        )
    )
    await world.deliver(ended)
    assert await world.item() is None


@_async_test
async def test_an_event_older_than_the_stored_aggregate_seq_is_ignored(
    integration_session_maker: SessionMaker,
) -> None:
    world = _Projection(integration_session_maker)
    request = producer.participation(
        world.event_id,
        world.user_id,
        status=ParticipationStatus.PENDING,
        join_path=JoinPath.APPROVAL,
    )
    created = await world.emit(
        join_request_created_event(
            request, event_title="Board games night", organizer_id=uuid4(), created_at=NOW
        )
    )
    approved = await world.emit(
        join_request_approved_event(
            request, outcome="waitlisted", waitlist_entry_id=uuid4(), decided_at=NOW
        )
    )

    world.now(ViewerRelation.WAITLISTED, request.id)
    await world.deliver(approved)
    # Even with participations reporting `pending`, the older event of the request is ignored.
    world.now(ViewerRelation.PENDING, request.id)
    await world.deliver(created)

    item = await world.item()
    assert item is not None
    assert (item.relation, item.source_aggregate_seq) == (
        PlanItemRelation.WAITLISTED,
        approved.aggregate_seq,
    )


@_async_test
async def test_an_erased_user_gets_no_item_and_the_delivery_is_recorded(
    integration_session_maker: SessionMaker,
) -> None:
    world = _Projection(integration_session_maker)
    joined_participation = producer.participation(world.event_id, world.user_id)
    world.now(ViewerRelation.GOING, joined_participation.id)
    world.accounts.erased.add(world.user_id)

    joined = await world.emit(
        participation_joined_event(
            joined_participation, joined_at=NOW, event_start_at=producer.PAYLOAD_START
        )
    )
    assert await world.deliver(joined) is True

    assert await world.item() is None
    assert await world.inbox_rows(joined.outbox_id) == 1
