"""Organizer-side projection and erasure cleanup on PostgreSQL (story 18-3).

The payloads are built by the producers' own builders (`events` and `users` domain events) and
go through the outbox and a real worker into the plans subscribers, so a change on the producer
side breaks these tests. `EventReader` and `AccountReader` are doubles; the item repository is
the real one. The repository methods of the story have one real-database test each."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.clock import utc_now
from app.common.events.envelope import DomainEvent
from app.core.dependencies import build_event_registry
from app.core.outbox.store import OutboxStore
from app.modules.events.domain.enums import EventState, PublishVia, ReviewReason
from app.modules.events.domain.events import (
    event_cancelled_event,
    event_changed_event,
    event_deleted_event,
    event_published_event,
    event_review_declined_event,
    event_review_requested_event,
)
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.subscribers.events import build_events_subscribers
from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_item_repository import (
    SqlAlchemyPlanItemRepository,
)
from app.modules.users.domain.entities import HeldScope
from app.modules.users.domain.events import user_deleted_event
from tests.events.application.entity_support import event_entity
from tests.outbox_harness import OutboxHarness
from tests.plans.fakes import (
    NOW,
    FakeAccountReader,
    FakeEventReader,
    FakeMembershipReader,
    InMemoryPlanReminderRepository,
    make_event_facts,
    make_plan_item,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


async def _store(maker: SessionMaker, *items: PlanItem) -> None:
    async with maker() as session:
        repository = SqlAlchemyPlanItemRepository(session)
        for item in items:
            await repository.upsert(item)
        await session.commit()


async def _get(maker: SessionMaker, item: PlanItem) -> PlanItem | None:
    async with maker() as session:
        return await SqlAlchemyPlanItemRepository(session).get(
            item.user_id, item.event_id, item.role
        )


async def _by_event(maker: SessionMaker, event_id: UUID) -> list[PlanItem]:
    async with maker() as session:
        return list(await SqlAlchemyPlanItemRepository(session).list_by_event(event_id))


class _Projection:
    """A worker with the plans organizer-side subscribers over the real item repository."""

    def __init__(self, settings: Any) -> None:
        self.events = FakeEventReader()
        self.accounts = FakeAccountReader()
        registry = build_event_registry()
        deps = PlansDeps(
            items_for=SqlAlchemyPlanItemRepository,
            accounts_for=lambda _session: self.accounts,
            events_for=lambda _session: self.events,
            memberships_for=lambda _session: FakeMembershipReader(),
            outbox_for=lambda session: OutboxStore(session, registry),
            clock=utc_now,
            reminders_for=lambda _session: InMemoryPlanReminderRepository(),
        )
        self.harness = OutboxHarness(
            settings, events=registry, jobs=(), subscribers=build_events_subscribers(deps)
        )

    async def deliver(self, event: DomainEvent) -> None:
        await self.harness.emit(
            event.aggregate_id, name=event.name, version=event.version, payload=event.payload
        )
        await self.harness.run_until_idle()


def _review_requested(event: Any, *, is_resume: bool = False) -> DomainEvent:
    return event_review_requested_event(
        event,
        reasons=(ReviewReason.PILOT,),
        is_resume=is_resume,
        requested_at=NOW,
        target_due_at=NOW + timedelta(hours=12),
        due_at=NOW + timedelta(hours=24),
        review_round=1,
    )


# --- repository methods (one real-database test each) ---


@_async_test
async def test_refresh_times_by_event_writes_only_the_items_of_the_event_whose_times_differ(
    integration_session_maker: SessionMaker,
) -> None:
    event_id = uuid4()
    start = NOW + timedelta(days=3)
    stale = make_plan_item(
        event_id=event_id, start_at=NOW + timedelta(days=1), source_aggregate_seq=4
    )
    current = make_plan_item(event_id=event_id, start_at=start, duration=timedelta(hours=2))
    other = make_plan_item(start_at=NOW + timedelta(days=1))
    await _store(integration_session_maker, stale, current, other)

    async with integration_session_maker() as session:
        changed = await SqlAlchemyPlanItemRepository(session).refresh_times_by_event(
            event_id, start, start + timedelta(hours=2), NOW + timedelta(minutes=1)
        )
        await session.commit()

    assert changed == 1
    assert await _get(integration_session_maker, stale) == replace(
        stale,
        start_at=start,
        end_at=start + timedelta(hours=2),
        updated_at=NOW + timedelta(minutes=1),
    )
    assert await _get(integration_session_maker, current) == current
    assert await _get(integration_session_maker, other) == other


@_async_test
async def test_mark_cancelled_by_event_sets_only_items_without_a_cancellation(
    integration_session_maker: SessionMaker,
) -> None:
    event_id = uuid4()
    earlier = NOW - timedelta(hours=1)
    open_item = make_plan_item(event_id=event_id)
    marked = make_plan_item(event_id=event_id, cancelled_at=earlier)
    other = make_plan_item()
    await _store(integration_session_maker, open_item, marked, other)

    async with integration_session_maker() as session:
        changed = await SqlAlchemyPlanItemRepository(session).mark_cancelled_by_event(
            event_id, NOW, NOW + timedelta(minutes=1)
        )
        await session.commit()

    assert changed == 1
    assert await _get(integration_session_maker, open_item) == replace(
        open_item, cancelled_at=NOW, updated_at=NOW + timedelta(minutes=1)
    )
    assert await _get(integration_session_maker, marked) == marked
    assert await _get(integration_session_maker, other) == other


@_async_test
async def test_delete_by_user_removes_every_role_of_the_user_only(
    integration_session_maker: SessionMaker,
) -> None:
    user_id = uuid4()
    going = make_plan_item(user_id=user_id)
    organizing = make_plan_item(
        user_id=user_id, role=PlanItemRole.ORGANIZER, relation=PlanItemRelation.ORGANIZING
    )
    other = make_plan_item(event_id=going.event_id)
    await _store(integration_session_maker, going, organizing, other)

    async with integration_session_maker() as session:
        deleted = await SqlAlchemyPlanItemRepository(session).delete_by_user(user_id)
        await session.commit()

    assert deleted == 2
    assert await _get(integration_session_maker, going) is None
    assert await _get(integration_session_maker, organizing) is None
    assert await _get(integration_session_maker, other) == other


@_async_test
async def test_lock_event_items_holds_the_event_lock_until_the_transaction_ends(
    integration_session_maker: SessionMaker,
) -> None:
    event_id = uuid4()
    probe = text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))")
    key = {"key": f"plans.event_items:{event_id}"}
    other = {"key": f"plans.event_items:{uuid4()}"}
    async with integration_session_maker() as holder:
        await SqlAlchemyPlanItemRepository(holder).lock_event_items(event_id)
        async with integration_session_maker() as contender:
            assert (await contender.execute(probe, key)).scalar_one() is False
            assert (await contender.execute(probe, other)).scalar_one() is True
            await contender.rollback()
        await holder.commit()
    async with integration_session_maker() as contender:
        assert (await contender.execute(probe, key)).scalar_one() is True
        await contender.rollback()


# --- producer payloads through the worker ---


@_async_test
async def test_the_organizer_item_follows_review_publication_change_and_cancellation(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    projection = _Projection(integration_settings)
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(days=5)
    event = event_entity(
        state=EventState.UNDER_REVIEW, start_at=start, end_at=start + timedelta(hours=3)
    )
    facts = projection.events.add(
        make_event_facts(
            event_id=event.id,
            organizer_id=event.organizer_id,
            state="under_review",
            start_at=start,
            duration=timedelta(hours=3),
        )
    )
    participant = make_plan_item(event_id=event.id, start_at=start, duration=timedelta(hours=3))
    await _store(integration_session_maker, participant)
    organizer_key = make_plan_item(
        user_id=event.organizer_id, event_id=event.id, role=PlanItemRole.ORGANIZER
    )

    async with projection.harness:
        await projection.deliver(_review_requested(event))
        under_review = await _get(integration_session_maker, organizer_key)
        await projection.deliver(
            event_review_declined_event(
                event,
                reason="Fix the description",
                rule_code=None,
                actor_id=uuid4(),
                case_id=None,
                declined_at=NOW,
            )
        )
        returned = await _get(integration_session_maker, organizer_key)
        await projection.deliver(
            event_published_event(
                event,
                via=PublishVia.RESUBMITTED,
                is_resume=False,
                published_at=NOW,
                review_round=1,
            )
        )
        published = await _get(integration_session_maker, organizer_key)

        moved = projection.events.add(
            replace(facts, start_at=start + timedelta(hours=2), end_at=start + timedelta(hours=6))
        )
        await projection.deliver(
            event_changed_event(
                event,
                changed_fields=("start_at", "end_at"),
                old={"start_at": start, "end_at": start + timedelta(hours=3)},
                new={"start_at": moved.start_at, "end_at": moved.end_at},
                schedule_or_place_changed=True,
                capacity_old=event.capacity,
                joined_user_ids=(participant.user_id,),
                waitlisted_user_ids=(),
                changed_at=NOW,
            )
        )
        cancelled_at = datetime.now(UTC).replace(microsecond=0)
        await projection.deliver(
            event_cancelled_event(
                event,
                previous_state=EventState.PUBLISHED,
                reason_code="organizer_cancelled",
                reason_text=None,
                cancelled_by="organizer",
                counted_in_reputation=True,
                joined_user_ids=(participant.user_id,),
                waitlisted_user_ids=(),
                cancelled_at=cancelled_at,
            )
        )

    assert under_review is not None and returned is not None and published is not None
    assert under_review.relation == PlanItemRelation.ORGANIZING
    assert (under_review.start_at, under_review.end_at) == (facts.start_at, facts.end_at)
    assert returned.id == under_review.id == published.id
    assert under_review.source_aggregate_seq < returned.source_aggregate_seq
    assert returned.source_aggregate_seq < published.source_aggregate_seq

    items = {item.role: item for item in await _by_event(integration_session_maker, event.id)}
    assert set(items) == {PlanItemRole.ORGANIZER, PlanItemRole.PARTICIPANT}
    for item in items.values():
        assert (item.start_at, item.end_at) == (moved.start_at, moved.end_at)
        assert item.cancelled_at == cancelled_at
    assert items[PlanItemRole.PARTICIPANT].relation == PlanItemRelation.GOING
    assert items[PlanItemRole.PARTICIPANT].source_aggregate_seq == participant.source_aggregate_seq
    assert items[PlanItemRole.ORGANIZER].source_aggregate_seq == published.source_aggregate_seq


@_async_test
async def test_a_re_review_of_a_frozen_event_keeps_its_items_and_deletion_removes_a_draft(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    projection = _Projection(integration_settings)
    frozen = event_entity(state=EventState.UNDER_REVIEW)
    projection.events.add(
        make_event_facts(
            event_id=frozen.id,
            organizer_id=frozen.organizer_id,
            state="under_review",
            start_at=frozen.start_at,
            duration=frozen.end_at - frozen.start_at,
        )
    )
    going = make_plan_item(event_id=frozen.id, start_at=frozen.start_at)
    draft = event_entity(state=EventState.UNDER_REVIEW, first_published_at=None)
    projection.events.add(
        make_event_facts(event_id=draft.id, organizer_id=draft.organizer_id, state="draft")
    )
    await _store(integration_session_maker, going)

    async with projection.harness:
        await projection.deliver(_review_requested(frozen, is_resume=True))
        await projection.deliver(_review_requested(draft))
        draft_item = await _by_event(integration_session_maker, draft.id)
        await projection.deliver(event_deleted_event(draft, deleted_at=NOW))

    frozen_items = {
        item.role: item for item in await _by_event(integration_session_maker, frozen.id)
    }
    assert set(frozen_items) == {PlanItemRole.ORGANIZER, PlanItemRole.PARTICIPANT}
    assert frozen_items[PlanItemRole.PARTICIPANT] == going
    assert [item.role for item in draft_item] == [PlanItemRole.ORGANIZER]
    assert await _by_event(integration_session_maker, draft.id) == []


@_async_test
async def test_the_users_deletion_payload_with_held_scopes_removes_all_items_of_the_user(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    projection = _Projection(integration_settings)
    user_id = uuid4()
    own = (
        make_plan_item(user_id=user_id),
        make_plan_item(user_id=user_id, relation=PlanItemRelation.PENDING),
        make_plan_item(
            user_id=user_id, role=PlanItemRole.ORGANIZER, relation=PlanItemRelation.ORGANIZING
        ),
    )
    other = make_plan_item(event_id=own[0].event_id)
    await _store(integration_session_maker, *own, other)

    async with projection.harness:
        await projection.deliver(
            user_deleted_event(
                user_id=user_id,
                deleted_at=NOW,
                held_scopes=(
                    HeldScope(
                        hold_id=uuid4(),
                        module="media",
                        object_type="media_object",
                        object_ids=(uuid4(),),
                    ),
                    HeldScope(
                        hold_id=uuid4(), module="chats", object_type="chat_message", object_ids=()
                    ),
                ),
            )
        )

    for item in own:
        assert await _get(integration_session_maker, item) is None
    assert await _get(integration_session_maker, other) == other
