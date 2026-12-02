"""`SqlAlchemyEventRepository` and the membership adapter over the events table."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.clock import utc_now
from app.common.contracts.event_membership import JoinAvailability
from app.modules.events.domain.enums import EventState, EventType, JoinPolicy
from app.modules.events.infrastructure.integrations.no_participations_membership_reader import (
    NoParticipationsMembershipReader,
)
from app.modules.events.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyEventRepository,
)
from tests.factories.events import seed_event

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


@_async_test
async def test_the_membership_facts_are_the_columns_of_existing_events(
    integration_session_maker: SessionMaker,
) -> None:
    organizer_id = uuid4()
    async with integration_session_maker() as session:
        event = await seed_event(
            session,
            organizer_id=organizer_id,
            capacity=6,
            join_policy=JoinPolicy.APPROVAL,
            audience=EventType.PRIVATE,
        )
        facts = await SqlAlchemyEventRepository(session).get_membership_facts([event.id, uuid4()])
        await session.rollback()

    assert set(facts) == {event.id}
    fact = facts[event.id]
    assert fact.organizer_id == organizer_id
    assert (fact.state, fact.capacity, fact.join_policy) == (
        EventState.PUBLISHED,
        6,
        JoinPolicy.APPROVAL,
    )


@_async_test
async def test_a_deleted_event_has_no_facts_and_no_ids_give_nothing(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        event = await seed_event(
            session, state=EventState.DRAFT, ever_published=False, deleted_at=utc_now()
        )
        repository = SqlAlchemyEventRepository(session)

        assert await repository.get_membership_facts([event.id]) == {}
        assert await repository.get_membership_facts([]) == {}
        await session.rollback()


@_async_test
async def test_the_adapter_reads_seats_and_availability_through_the_repository(
    integration_session_maker: SessionMaker,
) -> None:
    viewer_id = uuid4()
    async with integration_session_maker() as session:
        upcoming = await seed_event(
            session,
            capacity=8,
            start_at=utc_now() + timedelta(days=2),
            end_at=utc_now() + timedelta(days=2, hours=2),
        )
        own = await seed_event(session, organizer_id=viewer_id)
        reader = NoParticipationsMembershipReader(SqlAlchemyEventRepository(session))

        counts = await reader.get_counts([upcoming.id])
        availability = await reader.get_join_availability([upcoming.id, own.id], viewer_id)
        await session.rollback()

    assert counts[upcoming.id].seats_left == 7
    assert availability == {
        upcoming.id: JoinAvailability.JOIN
        if upcoming.join_policy == JoinPolicy.OPEN.value
        else JoinAvailability.REQUEST,
        own.id: JoinAvailability.MEMBER,
    }
