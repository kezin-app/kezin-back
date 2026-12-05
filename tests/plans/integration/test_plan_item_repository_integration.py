"""`SqlAlchemyPlanItemRepository` over PostgreSQL: one real-database test per method (epic 3
retro P2; `plans.md` §2)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_item_repository import (
    SqlAlchemyPlanItemRepository,
)
from tests.plans.fakes import NOW, make_plan_item

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


@_async_test
async def test_upsert_inserts_then_replaces_the_row_of_the_key_and_keeps_its_id(
    integration_session_maker: SessionMaker,
) -> None:
    item = make_plan_item(relation=PlanItemRelation.PENDING)
    async with integration_session_maker() as session:
        await SqlAlchemyPlanItemRepository(session).upsert(item)
        await session.commit()

    participation_id = uuid4()
    moved = replace(
        item,
        id=uuid4(),
        relation=PlanItemRelation.GOING,
        participation_id=participation_id,
        start_at=item.start_at + timedelta(hours=1),
        end_at=item.end_at + timedelta(hours=1),
        cancelled_at=NOW,
        source_aggregate_seq=5,
        updated_at=NOW + timedelta(minutes=1),
    )
    async with integration_session_maker() as session:
        await SqlAlchemyPlanItemRepository(session).upsert(moved)
        await session.commit()

    async with integration_session_maker() as session:
        found = await SqlAlchemyPlanItemRepository(session).get(
            item.user_id, item.event_id, PlanItemRole.PARTICIPANT
        )

    assert found == replace(moved, id=item.id)


@_async_test
async def test_get_finds_the_row_of_the_role_only_and_locks_on_request(
    integration_session_maker: SessionMaker,
) -> None:
    item = make_plan_item(role=PlanItemRole.ORGANIZER, relation=PlanItemRelation.ORGANIZING)
    async with integration_session_maker() as session:
        await SqlAlchemyPlanItemRepository(session).upsert(item)
        await session.commit()

    async with integration_session_maker() as session:
        repository = SqlAlchemyPlanItemRepository(session)
        assert (
            await repository.get(
                item.user_id, item.event_id, PlanItemRole.ORGANIZER, for_update=True
            )
            == item
        )
        assert await repository.get(item.user_id, item.event_id, PlanItemRole.PARTICIPANT) is None
        assert await repository.get(uuid4(), item.event_id, PlanItemRole.ORGANIZER) is None


@_async_test
async def test_delete_removes_only_the_row_of_the_key_and_reports_it(
    integration_session_maker: SessionMaker,
) -> None:
    participant = make_plan_item()
    organizer = make_plan_item(
        user_id=participant.user_id,
        event_id=participant.event_id,
        role=PlanItemRole.ORGANIZER,
        relation=PlanItemRelation.ORGANIZING,
    )
    async with integration_session_maker() as session:
        repository = SqlAlchemyPlanItemRepository(session)
        await repository.upsert(participant)
        await repository.upsert(organizer)
        await session.commit()

    async with integration_session_maker() as session:
        repository = SqlAlchemyPlanItemRepository(session)
        assert await repository.delete(
            participant.user_id, participant.event_id, PlanItemRole.PARTICIPANT
        )
        assert not await repository.delete(
            participant.user_id, participant.event_id, PlanItemRole.PARTICIPANT
        )
        await session.commit()

    async with integration_session_maker() as session:
        assert await SqlAlchemyPlanItemRepository(session).list_by_event(participant.event_id) == [
            organizer
        ]


@_async_test
async def test_list_by_event_returns_every_item_of_the_event_only(
    integration_session_maker: SessionMaker,
) -> None:
    event_id = uuid4()
    items = [make_plan_item(event_id=event_id) for _ in range(3)]
    other = make_plan_item()
    async with integration_session_maker() as session:
        repository = SqlAlchemyPlanItemRepository(session)
        for item in [*items, other]:
            await repository.upsert(item)
        await session.commit()

    async with integration_session_maker() as session:
        found = await SqlAlchemyPlanItemRepository(session).list_by_event(event_id)

    assert found == sorted(items, key=lambda item: item.user_id)
    assert await _empty(integration_session_maker)


async def _empty(session_maker: SessionMaker) -> bool:
    async with session_maker() as session:
        return list(await SqlAlchemyPlanItemRepository(session).list_by_event(uuid4())) == []


# Story 18-2: participant-side projection.


@_async_test
async def test_lock_participant_key_holds_the_key_until_the_transaction_ends(
    integration_session_maker: SessionMaker,
) -> None:
    """The lock exists before any row does: a second transaction on the same key waits, a
    transaction on another key does not (D-PLN-24)."""
    user_id, event_id = uuid4(), uuid4()
    async with integration_session_maker() as holder:
        await SqlAlchemyPlanItemRepository(holder).lock_participant_key(user_id, event_id)

        async with integration_session_maker() as other:
            await other.execute(text("SET LOCAL lock_timeout = '200ms'"))
            await SqlAlchemyPlanItemRepository(other).lock_participant_key(user_id, uuid4())
            await other.rollback()

        async with integration_session_maker() as waiter:
            await waiter.execute(text("SET LOCAL lock_timeout = '200ms'"))
            with pytest.raises(DBAPIError):
                await SqlAlchemyPlanItemRepository(waiter).lock_participant_key(user_id, event_id)
            await waiter.rollback()

        await holder.rollback()

    async with integration_session_maker() as session:
        await session.execute(text("SET LOCAL lock_timeout = '200ms'"))
        await SqlAlchemyPlanItemRepository(session).lock_participant_key(user_id, event_id)
        await session.rollback()
