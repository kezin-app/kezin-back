"""The participations constraints that guard seats over PostgreSQL (`participations.md` §2;
BRQ-05 R2, AC7, 4.7)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationEventCounterModel,
    ParticipationModel,
    WaitlistEntryModel,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


async def _insert_fails(session_maker: SessionMaker, *rows: Any) -> bool:
    async with session_maker() as session:
        session.add_all(rows)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return True
    return False


def _counter(**overrides: Any) -> ParticipationEventCounterModel:
    values: dict[str, Any] = {
        "event_id": uuid4(),
        "organizer_id": uuid4(),
        "capacity": 3,
        "start_at": NOW + timedelta(days=2),
        "end_at": NOW + timedelta(days=2, hours=2),
    }
    values.update(overrides)
    return ParticipationEventCounterModel(**values)


def _participation(event_id: UUID, user_id: UUID, status: str, **overrides: Any) -> Any:
    values: dict[str, Any] = {
        "event_id": event_id,
        "user_id": user_id,
        "status": status,
        "join_path": "open",
    }
    values.update(overrides)
    return ParticipationModel(**values)


@_async_test
async def test_the_counter_never_holds_more_going_than_capacity_minus_one(
    integration_session_maker: SessionMaker,
) -> None:
    assert not await _insert_fails(integration_session_maker, _counter(going_count=2))
    assert await _insert_fails(integration_session_maker, _counter(going_count=3))
    assert await _insert_fails(integration_session_maker, _counter(capacity=1))


@_async_test
async def test_one_active_participation_and_one_waiting_entry_per_user_and_event(
    integration_session_maker: SessionMaker,
) -> None:
    event_id, user_id = uuid4(), uuid4()
    assert not await _insert_fails(
        integration_session_maker, _participation(event_id, user_id, "going")
    )
    assert await _insert_fails(
        integration_session_maker, _participation(event_id, user_id, "pending")
    )
    # A user who left joins again: ended rows do not count.
    assert not await _insert_fails(
        integration_session_maker, _participation(event_id, user_id, "left", end_reason="self")
    )
    assert not await _insert_fails(
        integration_session_maker, WaitlistEntryModel(event_id=event_id, user_id=user_id)
    )
    assert await _insert_fails(
        integration_session_maker, WaitlistEntryModel(event_id=event_id, user_id=user_id)
    )


@_async_test
async def test_a_declined_or_expired_row_carries_its_reason(
    integration_session_maker: SessionMaker,
) -> None:
    assert await _insert_fails(
        integration_session_maker, _participation(uuid4(), uuid4(), "declined")
    )
    assert await _insert_fails(
        integration_session_maker, _participation(uuid4(), uuid4(), "expired")
    )
    assert not await _insert_fails(
        integration_session_maker,
        _participation(uuid4(), uuid4(), "expired", expiry_reason="event_started"),
    )
