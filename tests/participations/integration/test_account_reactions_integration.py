"""Account, block and data-export reactions over PostgreSQL (BRQ-05 A11; BRQ-11 A9, R6; BRQ-02 S5,
S6, R8, AC10; BRQ-13 A6, A7, AC7; Decisions Q-PARTICIPATIONS-11, D-15).

The users and blocks payloads come from the producers' event builders through the outbox JSON
conversion, and the subscribers are the ones `build_subscribers()` binds, so a change on either
side breaks these tests."""

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.events.envelope import EventEnvelope
from app.common.events.json_safe import to_json_safe
from app.core.dependencies import build_subscribers, get_export_providers
from app.core.outbox.models import OutboxEventModel
from app.modules.blocks.domain.entities import Block
from app.modules.blocks.domain.events import block_created_event
from app.modules.participations.application.subscribers import (
    WITHDRAW_BANNED_SUBSCRIBER,
    WITHDRAW_BLOCKED_SUBSCRIBER,
    WITHDRAW_DELETED_SUBSCRIBER,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationEventCounterModel,
    ParticipationModel,
    WaitlistEntryModel,
)
from app.modules.users.domain.entities import (
    AccountStatusChange,
    DeletionRequested,
    DerivedAccountStatus,
)
from app.modules.users.domain.enums import DeletionEventReason, StatusChangeCause, UserStatus
from app.modules.users.domain.events import (
    user_deletion_requested_event,
    user_status_changed_event,
)
from tests.participations.integration.test_join_event_integration import _async_test

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _envelope(name: str, version: int, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=datetime.now(UTC),
        aggregate_type="user",
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=to_json_safe(payload, "payload"),
    )


def _status_changed(user_id: UUID, status: UserStatus) -> EventEnvelope:
    event = user_status_changed_event(
        AccountStatusChange(
            user_id=user_id,
            previous_status=UserStatus.ACTIVE,
            derived=DerivedAccountStatus(
                status=status, status_until=None, status_reason_code=None, status_case_id=None
            ),
            cause=StatusChangeCause.MODERATION_APPLIED,
            authorization_version=2,
            at=datetime.now(UTC),
        )
    )
    return _envelope(event.name, event.version, dict(event.payload))


def _deletion_requested(user_id: UUID) -> EventEnvelope:
    event = user_deletion_requested_event(
        DeletionRequested(
            user_id=user_id,
            requested_at=datetime.now(UTC),
            scheduled_for=date.today() + timedelta(days=30),
            reason=DeletionEventReason.USER,
        )
    )
    return _envelope(event.name, event.version, dict(event.payload))


def _block_created(blocker_id: UUID, blocked_id: UUID) -> EventEnvelope:
    event = block_created_event(
        Block(
            id=uuid4(), blocker_id=blocker_id, blocked_id=blocked_id, created_at=datetime.now(UTC)
        )
    )
    return _envelope(event.name, event.version, dict(event.payload))


async def _deliver(maker: SessionMaker, name: str, envelope: EventEnvelope) -> None:
    subscriber = {item.name: item for item in build_subscribers()}[name]
    async with maker() as session:
        await subscriber.handle(envelope, session)
        await session.commit()


async def _counter(
    maker: SessionMaker, start_at: datetime, *, organizer_id: UUID | None = None, going: int = 0
) -> UUID:
    event_id = uuid4()
    async with maker() as session:
        session.add(
            ParticipationEventCounterModel(
                event_id=event_id,
                organizer_id=organizer_id or uuid4(),
                capacity=4,
                going_count=going,
                start_at=start_at,
                end_at=start_at + timedelta(hours=3),
                joinable=True,
            )
        )
        await session.commit()
    return event_id


async def _going(maker: SessionMaker, event_id: UUID, user_id: UUID) -> None:
    async with maker() as session:
        session.add(
            ParticipationModel(
                event_id=event_id,
                user_id=user_id,
                status="going",
                join_path="open",
                joined_at=datetime.now(UTC) - timedelta(days=1),
            )
        )
        await session.commit()


async def _request(
    maker: SessionMaker, event_id: UUID, user_id: UUID, *, approved_while_full: bool = False
) -> None:
    request_id = uuid4()
    async with maker() as session:
        session.add(
            ParticipationModel(
                id=request_id,
                event_id=event_id,
                user_id=user_id,
                status="pending",
                join_path="approval",
                requested_at=datetime.now(UTC) - timedelta(days=1),
                decision="approved" if approved_while_full else None,
                decided_by=uuid4() if approved_while_full else None,
                decided_at=datetime.now(UTC) if approved_while_full else None,
            )
        )
        await session.flush()
        if approved_while_full:
            session.add(
                WaitlistEntryModel(
                    event_id=event_id,
                    user_id=user_id,
                    participation_id=request_id,
                    is_priority=True,
                    created_at=datetime.now(UTC) - timedelta(days=1),
                )
            )
        await session.commit()


async def _waiting(maker: SessionMaker, event_id: UUID, user_id: UUID) -> None:
    async with maker() as session:
        session.add(
            WaitlistEntryModel(
                event_id=event_id, user_id=user_id, created_at=datetime.now(UTC) - timedelta(days=1)
            )
        )
        await session.commit()


async def _state(maker: SessionMaker, event_id: UUID, user_id: UUID) -> tuple[Any, ...]:
    """(participation statuses with end reasons, entry statuses, going_count)."""
    async with maker() as session:
        participations = (
            await session.execute(
                select(ParticipationModel.status, ParticipationModel.end_reason).where(
                    ParticipationModel.event_id == event_id, ParticipationModel.user_id == user_id
                )
            )
        ).all()
        entries = await session.scalars(
            select(WaitlistEntryModel.status).where(
                WaitlistEntryModel.event_id == event_id, WaitlistEntryModel.user_id == user_id
            )
        )
        counter = await session.get(ParticipationEventCounterModel, event_id)
        assert counter is not None
        return [tuple(row) for row in participations], list(entries), counter.going_count


async def _names(maker: SessionMaker, user_id: UUID) -> list[str]:
    async with maker() as session:
        rows = await session.scalars(
            select(OutboxEventModel.name)
            .where(
                func.coalesce(
                    OutboxEventModel.payload["user_id"].astext,
                    OutboxEventModel.payload["requester_id"].astext,
                )
                == str(user_id),
                OutboxEventModel.name.like("participations.%"),
            )
            .order_by(OutboxEventModel.name)
        )
        return list(rows)


@_async_test
async def test_a_ban_withdraws_the_user_and_a_suspension_keeps_everything(
    integration_session_maker: SessionMaker,
) -> None:
    maker, user = integration_session_maker, uuid4()
    upcoming = datetime.now(UTC) + timedelta(days=2)
    going = await _counter(maker, upcoming, going=1)
    await _going(maker, going, user)
    requested = await _counter(maker, upcoming)
    await _request(maker, requested, user)
    waiting = await _counter(maker, upcoming)
    await _waiting(maker, waiting, user)
    approved = await _counter(maker, upcoming)
    await _request(maker, approved, user, approved_while_full=True)
    ended = await _counter(maker, datetime.now(UTC) - timedelta(days=2), going=1)
    await _going(maker, ended, user)

    await _deliver(maker, WITHDRAW_BANNED_SUBSCRIBER, _status_changed(user, UserStatus.SUSPENDED))
    assert await _state(maker, going, user) == ([("going", None)], [], 1)
    assert await _names(maker, user) == []

    banned = _status_changed(user, UserStatus.BANNED)
    await _deliver(maker, WITHDRAW_BANNED_SUBSCRIBER, banned)
    await _deliver(maker, WITHDRAW_BANNED_SUBSCRIBER, banned)  # nothing left the second time

    assert await _state(maker, going, user) == ([("left", "removed_by_moderation")], [], 0)
    assert await _state(maker, requested, user) == ([("cancelled", None)], [], 0)
    assert await _state(maker, waiting, user) == ([], ["left"], 0)
    assert await _state(maker, approved, user) == ([("cancelled", None)], ["left"], 0)
    assert await _state(maker, ended, user) == ([("going", None)], [], 1)
    assert await _names(maker, user) == [
        "participations.join_request.cancelled",
        "participations.join_request.cancelled",
        "participations.participation.ended",
        "participations.waitlist.left",
        "participations.waitlist.left",
    ]


@_async_test
async def test_a_deletion_request_ends_participations_as_account_closed(
    integration_session_maker: SessionMaker,
) -> None:
    maker, user = integration_session_maker, uuid4()
    going = await _counter(maker, datetime.now(UTC) + timedelta(days=2), going=1)
    await _going(maker, going, user)

    await _deliver(maker, WITHDRAW_DELETED_SUBSCRIBER, _deletion_requested(user))

    assert await _state(maker, going, user) == ([("left", "account_closed")], [], 0)
    async with maker() as session:
        jobs = await session.scalar(
            select(func.count())
            .select_from(OutboxEventModel)
            .where(
                OutboxEventModel.name == "job:participations.promote_waitlist",
                OutboxEventModel.payload["event_id"].astext == str(going),
            )
        )
    assert jobs == 1


@_async_test
async def test_a_block_removes_the_user_from_the_blockers_upcoming_events_only(
    integration_session_maker: SessionMaker,
) -> None:
    maker, user, blocker = integration_session_maker, uuid4(), uuid4()
    upcoming = await _counter(
        maker, datetime.now(UTC) + timedelta(days=2), organizer_id=blocker, going=1
    )
    await _going(maker, upcoming, user)
    in_progress = await _counter(
        maker, datetime.now(UTC) - timedelta(hours=1), organizer_id=blocker, going=1
    )
    await _going(maker, in_progress, user)
    other = await _counter(maker, datetime.now(UTC) + timedelta(days=2), going=1)
    await _going(maker, other, user)

    await _deliver(maker, WITHDRAW_BLOCKED_SUBSCRIBER, _block_created(blocker, user))

    assert await _state(maker, upcoming, user) == ([("left", "blocked")], [], 0)
    assert await _state(maker, in_progress, user) == ([("going", None)], [], 1)
    assert await _state(maker, other, user) == ([("going", None)], [], 1)


@_async_test
async def test_the_export_holds_the_users_own_rows_without_other_people(
    integration_session_maker: SessionMaker,
) -> None:
    maker, user, someone = integration_session_maker, uuid4(), uuid4()
    approved = await _counter(maker, datetime.now(UTC) + timedelta(days=2))
    await _request(maker, approved, user, approved_while_full=True)
    await _going(maker, approved, someone)
    async with maker() as session:
        decided_by = await session.scalar(
            select(ParticipationModel.decided_by).where(ParticipationModel.user_id == user)
        )
    (provider,) = [p for p in get_export_providers() if p.module == "participations"]

    section = await provider.export_user_data(user)

    assert len(section["participations"]) == 1  # type: ignore[arg-type]
    assert len(section["waitlist_entries"]) == 1  # type: ignore[arg-type]
    text = json.dumps(section)
    assert str(someone) not in text and str(decided_by) not in text
