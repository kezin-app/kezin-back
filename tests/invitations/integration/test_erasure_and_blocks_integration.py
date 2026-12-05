"""Erasure and block reactions through the outbox harness (invitations.md §6.2, §7; BRQ-02 R7, S5;
BRQ-07 A7, AC9; D-17). The events are emitted with the platform test helper; the chain with a
real deletion request is covered by the users epic's deletion tests and by the blocks epic."""

import asyncio
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.common.contracts import blocks_events, users_events
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import (
    InvitationModel,
    PrivateLinkModel,
    PrivateLinkRedemptionModel,
)
from tests.integration_helpers import run_db_operation
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration


def _invite(sender: UUID, recipient: UUID) -> UUID:
    invitation = InvitationModel(
        event_id=uuid4(),
        sender_id=sender,
        recipient_id=recipient,
        sender_local_date=date(2026, 12, 1),
    )

    async def write(session: Any) -> None:
        session.add(invitation)
        await session.commit()

    run_db_operation(write)
    return invitation.id


def _emit(settings: Any, *events: tuple[str, int, UUID, dict[str, Any]]) -> None:
    async def run() -> None:
        async with OutboxHarness(
            settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            for name, version, aggregate, payload in events:
                await harness.emit(aggregate, name=name, version=version, payload=payload)
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(run())


def _present(*ids: UUID) -> set[UUID]:
    async def read(session: Any) -> set[UUID]:
        rows = await session.execute(select(InvitationModel.id).where(InvitationModel.id.in_(ids)))
        return set(rows.scalars())

    return run_db_operation(read)


def test_a_deleted_user_loses_invitations_and_redemptions_except_held_ids_until_release(
    integration_settings: Any,
) -> None:
    user, other = uuid4(), uuid4()
    sent, received, held, unrelated = (
        _invite(user, other),
        _invite(other, user),
        _invite(user, uuid4()),
        _invite(other, uuid4()),
    )
    link = PrivateLinkModel(event_id=uuid4(), created_by=other)

    async def redeem(session: Any) -> None:
        session.add(link)
        await session.flush()
        session.add(
            PrivateLinkRedemptionModel(
                private_link_id=link.id, user_id=user, event_id=link.event_id
            )
        )
        await session.commit()

    run_db_operation(redeem)
    deleted = {
        "user_id": str(user),
        "deleted_at": datetime.now(UTC).isoformat(),
        "held_scopes": [
            {
                "hold_id": str(uuid4()),
                "module": "invitations",
                "object_type": "invitation",
                "object_ids": [str(held)],
            },
            {
                "hold_id": str(uuid4()),
                "module": "media",
                "object_type": "media",
                "object_ids": [str(received)],
            },
        ],
    }

    _emit(
        integration_settings,
        (users_events.USER_DELETED, users_events.USER_DELETED_VERSION, user, deleted),
    )

    assert _present(sent, received, held, unrelated) == {held, unrelated}

    async def redemptions(session: Any) -> int:
        rows = await session.execute(
            select(PrivateLinkRedemptionModel).where(PrivateLinkRedemptionModel.user_id == user)
        )
        return len(rows.scalars().all())

    assert run_db_operation(redemptions) == 0
    released = {
        "hold_id": str(uuid4()),
        "user_id": str(user),
        "module": "invitations",
        "object_type": "invitation",
        "object_ids": [str(held)],
        "released_at": datetime.now(UTC).isoformat(),
    }
    other_module = {**released, "module": "media", "object_ids": [str(unrelated)]}
    _emit(
        integration_settings,
        (users_events.LEGAL_HOLD_RELEASED, 1, user, other_module),
        (users_events.LEGAL_HOLD_RELEASED, 1, user, released),
    )

    assert _present(held, unrelated) == {unrelated}


def test_a_block_withholds_only_pending_invitations_from_the_blocked_user_to_the_blocker(
    integration_settings: Any,
) -> None:
    blocker, blocked = uuid4(), uuid4()
    pending, reverse, elsewhere = (
        _invite(blocked, blocker),
        _invite(blocker, blocked),
        _invite(blocked, uuid4()),
    )

    _emit(
        integration_settings,
        (
            blocks_events.BLOCK_CREATED,
            blocks_events.BLOCK_CREATED_VERSION,
            uuid4(),
            {
                "blocker_id": str(blocker),
                "blocked_id": str(blocked),
                "created_at": datetime.now(UTC).isoformat(),
            },
        ),
    )

    async def delivered(session: Any) -> dict[UUID, bool]:
        rows = await session.execute(
            select(InvitationModel.id, InvitationModel.delivered).where(
                InvitationModel.id.in_([pending, reverse, elsewhere])
            )
        )
        return {row[0]: row[1] for row in rows.all()}

    assert run_db_operation(delivered) == {pending: False, reverse: True, elsewhere: True}
