"""The invitations tables over PostgreSQL: checks, the one-active-link index and the unique keys
(`invitations.md` §2; BRQ-07 R3, R11, AC5)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import (
    InvitationCooldownModel,
    InvitationModel,
    PrivateLinkModel,
    PrivateLinkRedemptionModel,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def _link(event_id: UUID, **overrides: Any) -> PrivateLinkModel:
    values: dict[str, Any] = {"event_id": event_id, "created_by": uuid4()}
    values.update(overrides)
    return PrivateLinkModel(**values)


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
async def test_a_link_gets_defaults_and_one_active_link_per_event(
    integration_session_maker: SessionMaker,
) -> None:
    event_id = uuid4()
    async with integration_session_maker() as session:
        first = _link(event_id)
        session.add(first)
        await session.commit()
        await session.refresh(first)
        assert (first.status, first.uses_count, first.max_uses) == ("active", 0, None)

    assert await _insert_fails(integration_session_maker, _link(event_id))
    assert not await _insert_fails(integration_session_maker, _link(event_id, status="revoked"))
    assert not await _insert_fails(integration_session_maker, _link(uuid4()))


@_async_test
async def test_link_checks_refuse_a_bad_status_limit_and_uses(
    integration_session_maker: SessionMaker,
) -> None:
    assert await _insert_fails(integration_session_maker, _link(uuid4(), status="gone"))
    assert await _insert_fails(integration_session_maker, _link(uuid4(), max_uses=0))
    assert await _insert_fails(integration_session_maker, _link(uuid4(), max_uses=2, uses_count=3))
    assert await _insert_fails(integration_session_maker, _link(uuid4(), expired_reason="because"))
    assert not await _insert_fails(
        integration_session_maker, _link(uuid4(), max_uses=2, uses_count=2)
    )


@_async_test
async def test_a_redemption_is_one_per_link_and_user(
    integration_session_maker: SessionMaker,
) -> None:
    link = _link(uuid4(), status="revoked")
    user_id = uuid4()
    async with integration_session_maker() as session:
        session.add(link)
        await session.commit()

    def redemption() -> PrivateLinkRedemptionModel:
        return PrivateLinkRedemptionModel(
            private_link_id=link.id, user_id=user_id, event_id=link.event_id
        )

    assert not await _insert_fails(integration_session_maker, redemption())
    assert await _insert_fails(integration_session_maker, redemption())
    assert await _insert_fails(
        integration_session_maker,
        PrivateLinkRedemptionModel(private_link_id=uuid4(), user_id=uuid4(), event_id=uuid4()),
    )


def _invitation(event_id: UUID, sender_id: UUID, recipient_id: UUID, **overrides: Any) -> Any:
    values: dict[str, Any] = {
        "event_id": event_id,
        "sender_id": sender_id,
        "recipient_id": recipient_id,
        "sender_local_date": date(2026, 12, 1),
    }
    values.update(overrides)
    return InvitationModel(**values)


@_async_test
async def test_an_invitation_is_unique_per_event_sender_and_recipient(
    integration_session_maker: SessionMaker,
) -> None:
    event_id, sender_id, recipient_id = uuid4(), uuid4(), uuid4()
    async with integration_session_maker() as session:
        row = _invitation(event_id, sender_id, recipient_id)
        session.add(row)
        await session.commit()
        await session.refresh(row)
        assert (row.status, row.delivered) == ("sent", True)

    assert await _insert_fails(
        integration_session_maker, _invitation(event_id, sender_id, recipient_id)
    )
    assert not await _insert_fails(
        integration_session_maker, _invitation(event_id, sender_id, uuid4())
    )
    assert await _insert_fails(
        integration_session_maker, _invitation(uuid4(), sender_id, uuid4(), status="seen")
    )


@_async_test
async def test_a_cooldown_is_unique_per_decision_and_checks_status_and_source(
    integration_session_maker: SessionMaker,
) -> None:
    decision_id = uuid4()

    def cooldown(**overrides: Any) -> InvitationCooldownModel:
        values: dict[str, Any] = {
            "user_id": uuid4(),
            "source": "automated",
            "decision_id": decision_id,
            "until": NOW,
        }
        values.update(overrides)
        return InvitationCooldownModel(**values)

    assert not await _insert_fails(integration_session_maker, cooldown())
    assert await _insert_fails(integration_session_maker, cooldown())
    assert await _insert_fails(integration_session_maker, cooldown(decision_id=uuid4(), source="x"))
    assert await _insert_fails(
        integration_session_maker, cooldown(decision_id=uuid4(), status="paused")
    )
