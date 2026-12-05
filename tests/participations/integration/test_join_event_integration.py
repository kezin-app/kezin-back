"""Join, join request and cancel over PostgreSQL (BRQ-05 S1, S2, R2, R3, AC1, AC2, AC7, AC15;
BRQ-02 AC6): the counter lock never overbooks the last seat under parallel joins, a restricted
user on an Open event gets a request, and every write lands with its outbox event."""

import asyncio
import functools
from collections.abc import Callable, Coroutine, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.eligibility import ParticipantEligibility
from app.common.contracts.event_facts import EventFacts
from app.common.contracts.event_join_rights import JoinRight
from app.common.exceptions.base import ApplicationError
from app.core.database import SqlAlchemyUnitOfWork
from app.core.dependencies import build_event_registry
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.participations.application.dto import Relation
from app.modules.participations.application.use_cases.cancel_join_request import (
    CancelJoinRequestUseCase,
)
from app.modules.participations.application.use_cases.join_event import JoinEventUseCase
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationEventCounterModel,
    ParticipationModel,
    ReliabilityRestrictionModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyParticipationRepository,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
START = NOW + timedelta(days=3)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def _event(event_id: UUID, organizer_id: UUID, *, capacity: int, policy: str) -> EventFacts:
    return EventFacts(
        event_id=event_id,
        organizer_id=organizer_id,
        type="public",
        state="published",
        title="Board games",
        category_id=uuid4(),
        city_id=uuid4(),
        start_at=START,
        end_at=START + timedelta(hours=2),
        capacity=capacity,
        join_policy=policy,  # type: ignore[arg-type]
        restriction=None,
        place_id=None,
        place_name=None,
        location_text="Address",
        location_lat=43.2,
        location_lng=76.9,
        meeting_point_text=None,
        cover_media_id=None,
        cancelled_at=None,
        first_published_at=NOW,
        last_material_change_at=None,
        review_round=0,
    )


class _Events:
    def __init__(self, event: EventFacts) -> None:
        self._event = event

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        return self._event if event_id == self._event.event_id else None

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        return {self._event.event_id: self._event}

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        return []


class _Eligibility:
    async def get_eligibility(self, user_id: UUID, on: date) -> ParticipantEligibility:
        return ParticipantEligibility(
            account_status="active",
            phone_verified=True,
            participant_acknowledgment_accepted=True,
            age_years=30,
            gender=None,
        )


class _NoBlocks:
    async def has_blocked(self, blocker_id: UUID, blocked_id: UUID) -> bool:
        return False


class _NoJoinRight:
    async def get_join_right(self, event_id: UUID, user_id: UUID) -> JoinRight:
        return JoinRight(granted=False, via=None)


class _NoLinkUse:
    async def record_join_use(self, session: AsyncSession, event_id: UUID, user_id: UUID) -> None:
        return None


def _join(session: AsyncSession, event: EventFacts) -> JoinEventUseCase:
    return JoinEventUseCase(
        session,
        SqlAlchemyParticipationRepository(session),
        _Events(event),
        _Eligibility(),
        _NoBlocks(),  # type: ignore[arg-type]
        _NoJoinRight(),
        _NoLinkUse(),
        OutboxStore(session, build_event_registry()),
        SqlAlchemyUnitOfWork(session),
        clock=lambda: NOW,
    )


def _cancel(session: AsyncSession, event: EventFacts) -> CancelJoinRequestUseCase:
    return CancelJoinRequestUseCase(
        SqlAlchemyParticipationRepository(session),
        _Events(event),
        OutboxStore(session, build_event_registry()),
        SqlAlchemyUnitOfWork(session),
        clock=lambda: NOW,
    )


async def _seed_counter(maker: SessionMaker, event: EventFacts) -> None:
    async with maker() as session:
        session.add(
            ParticipationEventCounterModel(
                event_id=event.event_id,
                organizer_id=event.organizer_id,
                capacity=event.capacity,
                start_at=event.start_at,
                end_at=event.end_at,
                joinable=True,
            )
        )
        await session.commit()


async def _outbox_names(maker: SessionMaker) -> list[str]:
    async with maker() as session:
        return list(
            await session.scalars(select(OutboxEventModel.name).order_by(OutboxEventModel.name))
        )


@_async_test
async def test_parallel_joins_on_the_last_seat_give_exactly_one_going(
    integration_session_maker: SessionMaker,
) -> None:
    event = _event(uuid4(), uuid4(), capacity=2, policy="open")  # one participant seat
    await _seed_counter(integration_session_maker, event)

    async def join(user_id: UUID) -> str:
        async with integration_session_maker() as session:
            try:
                state = await _join(session, event).execute(user_id, event.event_id)
            except ApplicationError as error:
                await session.rollback()
                return error.code
            return state.relation.value

    results = await asyncio.gather(*(join(uuid4()) for _ in range(6)))

    async with integration_session_maker() as session:
        counter = await session.get(ParticipationEventCounterModel, event.event_id)
        going = list(await session.scalars(select(ParticipationModel.status)))
    assert sorted(results) == ["EVENT_FULL"] * 5 + ["going"]
    assert counter is not None and counter.going_count == 1
    assert going == ["going"]
    assert await _outbox_names(integration_session_maker) == ["participations.participation.joined"]


@_async_test
async def test_an_open_join_is_idempotent(integration_session_maker: SessionMaker) -> None:
    event = _event(uuid4(), uuid4(), capacity=5, policy="open")
    user_id = uuid4()
    await _seed_counter(integration_session_maker, event)

    for _ in range(2):
        async with integration_session_maker() as session:
            state = await _join(session, event).execute(user_id, event.event_id)
        assert state.relation is Relation.GOING

    async with integration_session_maker() as session:
        counter = await session.get(ParticipationEventCounterModel, event.event_id)
    assert counter is not None and counter.going_count == 1
    assert await _outbox_names(integration_session_maker) == ["participations.participation.joined"]


@_async_test
async def test_a_restricted_user_requests_an_open_event_and_cancels_the_request(
    integration_session_maker: SessionMaker,
) -> None:
    event = _event(uuid4(), uuid4(), capacity=2, policy="open")
    user_id = uuid4()
    await _seed_counter(integration_session_maker, event)
    async with integration_session_maker() as session:
        session.add(
            ReliabilityRestrictionModel(
                user_id=user_id,
                source="automated",
                decision_id=uuid4(),
                reason_code="reliability_below_threshold",
                metric_percent=40,
                confirmations_count=10,
                applied_at=NOW - timedelta(days=1),
            )
        )
        await session.commit()

    async with integration_session_maker() as session:
        requested = await _join(session, event).execute(user_id, event.event_id)
    async with integration_session_maker() as session:
        cancelled = await _cancel(session, event).execute(user_id, event.event_id)
    async with integration_session_maker() as session:
        with pytest.raises(ApplicationError) as again:
            await _cancel(session, event).execute(user_id, event.event_id)
        counter = await session.get(ParticipationEventCounterModel, event.event_id)

    assert requested.relation is Relation.PENDING
    assert requested.participation is not None
    assert requested.participation.via_reliability_restriction is True
    assert cancelled.relation is Relation.NONE
    assert again.value.code == "JOIN_REQUEST_NOT_PENDING"
    assert counter is not None and counter.going_count == 0  # a request takes no seat
    assert await _outbox_names(integration_session_maker) == [
        "participations.join_request.cancelled",
        "participations.join_request.created",
    ]
