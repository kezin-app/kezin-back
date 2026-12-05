"""The plans tables over PostgreSQL: checks, the item key and the one-scheduled-reminder key
(`plans.md` §2; BRQ-08 4.7, R3)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.plans.infrastructure.persistence.sqlalchemy_models import (
    PlanItemModel,
    PlanReminderModel,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def _item(**overrides: Any) -> PlanItemModel:
    values: dict[str, Any] = {
        "user_id": uuid4(),
        "event_id": uuid4(),
        "role": "participant",
        "relation": "going",
        "start_at": NOW + timedelta(days=1),
        "end_at": NOW + timedelta(days=1, hours=2),
        "source_aggregate_seq": 1,
    }
    values.update(overrides)
    return PlanItemModel(**values)


def _reminder(**overrides: Any) -> PlanReminderModel:
    values: dict[str, Any] = {
        "user_id": uuid4(),
        "event_id": uuid4(),
        "kind": "r24",
        "fire_at": NOW + timedelta(hours=1),
    }
    values.update(overrides)
    return PlanReminderModel(**values)


async def _insert_fails(session_maker: SessionMaker, *rows: Any) -> bool:
    async with session_maker() as session:
        session.add_all(rows)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return True
    return False


@_async_test
async def test_an_item_is_one_per_user_event_and_role(
    integration_session_maker: SessionMaker,
) -> None:
    user_id, event_id = uuid4(), uuid4()
    async with integration_session_maker() as session:
        session.add(_item(user_id=user_id, event_id=event_id))
        session.add(
            _item(user_id=user_id, event_id=event_id, role="organizer", relation="organizing")
        )
        await session.commit()

    assert await _insert_fails(
        integration_session_maker,
        _item(user_id=user_id, event_id=event_id, relation="waitlisted"),
    )


@pytest.mark.parametrize(
    "overrides",
    [{"role": "guest"}, {"relation": "attended"}, {"relation": "none"}],
    ids=["role", "relation-attended", "relation-none"],
)
@_async_test
async def test_an_item_rejects_an_unknown_role_or_relation(
    integration_session_maker: SessionMaker, overrides: dict[str, Any]
) -> None:
    assert await _insert_fails(integration_session_maker, _item(**overrides))


@_async_test
async def test_a_reminder_is_scheduled_by_default_and_one_scheduled_per_user_event_and_kind(
    integration_session_maker: SessionMaker,
) -> None:
    user_id, event_id = uuid4(), uuid4()
    async with integration_session_maker() as session:
        reminder = _reminder(user_id=user_id, event_id=event_id)
        session.add(reminder)
        session.add(_reminder(user_id=user_id, event_id=event_id, kind="r2"))
        await session.commit()
        await session.refresh(reminder)
        assert reminder.status == "scheduled"
        assert reminder.created_at is not None

    assert await _insert_fails(
        integration_session_maker, _reminder(user_id=user_id, event_id=event_id)
    )


@_async_test
async def test_sent_and_cancelled_reminders_do_not_block_a_new_scheduled_one(
    integration_session_maker: SessionMaker,
) -> None:
    user_id, event_id = uuid4(), uuid4()
    async with integration_session_maker() as session:
        session.add_all(
            [
                _reminder(user_id=user_id, event_id=event_id, status="sent", sent_at=NOW),
                _reminder(user_id=user_id, event_id=event_id, status="cancelled", cancelled_at=NOW),
                _reminder(user_id=user_id, event_id=event_id),
            ]
        )
        await session.commit()


@pytest.mark.parametrize("overrides", [{"kind": "r1"}, {"status": "fired"}], ids=["kind", "status"])
@_async_test
async def test_a_reminder_rejects_an_unknown_kind_or_status(
    integration_session_maker: SessionMaker, overrides: dict[str, Any]
) -> None:
    assert await _insert_fails(integration_session_maker, _reminder(**overrides))
