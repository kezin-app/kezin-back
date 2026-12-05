"""The aggregate reads of `SqlAlchemyParticipationRepository` over PostgreSQL: event tallies, a
user's active counts and the waitlist position (BRQ-05 S2, S3; BRQ-02 S3 step 3)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
    WaitlistEntryModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyParticipationRepository,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


@_async_test
async def test_tallies_active_counts_and_the_waitlist_position_are_read_in_one_query_each(
    integration_session_maker: SessionMaker,
) -> None:
    event_id, other_event_id, user_id = uuid4(), uuid4(), uuid4()
    first, second = uuid4(), uuid4()
    async with integration_session_maker() as session:
        session.add_all(
            [
                ParticipationModel(
                    event_id=event_id, user_id=user_id, status="going", join_path="open"
                ),
                ParticipationModel(
                    event_id=event_id, user_id=uuid4(), status="going", join_path="open"
                ),
                ParticipationModel(
                    event_id=other_event_id,
                    user_id=user_id,
                    status="pending",
                    join_path="approval",
                    requested_at=NOW,
                ),
                WaitlistEntryModel(
                    event_id=event_id, user_id=first, created_at=NOW - timedelta(minutes=2)
                ),
                WaitlistEntryModel(
                    event_id=event_id, user_id=second, created_at=NOW - timedelta(minutes=1)
                ),
                WaitlistEntryModel(event_id=uuid4(), user_id=user_id),
            ]
        )
        await session.flush()
        repository = SqlAlchemyParticipationRepository(session)

        tallies = await repository.get_tallies([event_id, other_event_id])
        counts = await repository.count_user_active(user_id)
        positions = await repository.list_waiting_entries_of_user(second, [event_id])
        await session.rollback()

    assert tallies[event_id].waitlist_count == 2
    assert tallies[event_id].confirmed_count == 0
    assert tallies[other_event_id].pending_count == 1
    assert counts == (1, 1, 1)
    assert positions[event_id].position == 2
