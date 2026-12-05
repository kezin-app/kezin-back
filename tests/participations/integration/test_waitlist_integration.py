"""Waitlist, leave and the promotion job over PostgreSQL (BRQ-05 S3, S5, R4, R9, A6, A8, AC6,
AC7, AC12): two simultaneous leaves promote the queue through the real worker without
overbooking, the priority entry goes first, a frozen event promotes nobody, and a late leave is
flagged privately."""

import asyncio
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.clock import utc_now
from app.common.contracts.event_facts import EventFacts
from app.common.exceptions.base import ApplicationError
from app.core.database import SqlAlchemyUnitOfWork
from app.core.dependencies import build_event_registry, build_module_jobs
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.participations.application.dto import Relation
from app.modules.participations.application.use_cases.join_waitlist import JoinWaitlistUseCase
from app.modules.participations.application.use_cases.leave_event import LeaveEventUseCase
from app.modules.participations.application.use_cases.leave_waitlist import LeaveWaitlistUseCase
from app.modules.participations.application.use_cases.promote_waitlist import (
    PromoteWaitlistUseCase,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationEventCounterModel,
    ParticipationModel,
    WaitlistEntryModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyParticipationRepository,
)
from tests.outbox_harness import OutboxHarness
from tests.participations.integration.test_join_event_integration import (
    _async_test,
    _Eligibility,
    _event,
    _Events,
    _join,
    _NoBlocks,
    _NoJoinRight,
    _NoLinkUse,
    _outbox_names,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _at(event: EventFacts, start_at: datetime) -> EventFacts:
    return EventFacts(
        **{**event.__dict__, "start_at": start_at, "end_at": start_at + timedelta(hours=2)}
    )


def _join_waitlist(session: AsyncSession, event: EventFacts, now: datetime) -> JoinWaitlistUseCase:
    return JoinWaitlistUseCase(
        session,
        SqlAlchemyParticipationRepository(session),
        _Events(event),
        _Eligibility(),
        _NoBlocks(),  # type: ignore[arg-type]
        _NoJoinRight(),
        _NoLinkUse(),
        OutboxStore(session, build_event_registry()),
        SqlAlchemyUnitOfWork(session),
        clock=lambda: now,
    )


def _leave(session: AsyncSession, event: EventFacts, now: datetime) -> LeaveEventUseCase:
    return LeaveEventUseCase(
        SqlAlchemyParticipationRepository(session),
        _Events(event),
        OutboxStore(session, build_event_registry()),
        SqlAlchemyUnitOfWork(session),
        clock=lambda: now,
    )


def _leave_waitlist(
    session: AsyncSession, event: EventFacts, now: datetime
) -> LeaveWaitlistUseCase:
    return LeaveWaitlistUseCase(
        SqlAlchemyParticipationRepository(session),
        _Events(event),
        OutboxStore(session, build_event_registry()),
        SqlAlchemyUnitOfWork(session),
        clock=lambda: now,
    )


async def _seed_counter(
    maker: SessionMaker,
    event: EventFacts,
    *,
    joinable: bool = True,
    last_material_change_at: datetime | None = None,
) -> None:
    async with maker() as session:
        session.add(
            ParticipationEventCounterModel(
                event_id=event.event_id,
                organizer_id=event.organizer_id,
                capacity=event.capacity,
                start_at=event.start_at,
                end_at=event.end_at,
                joinable=joinable,
                last_material_change_at=last_material_change_at,
            )
        )
        await session.commit()


async def _code(maker: SessionMaker, call) -> str:
    async with maker() as session:
        with pytest.raises(ApplicationError) as error:
            await call(session)
        return error.value.code


async def _going(maker: SessionMaker, event_id: UUID) -> tuple[int, set[UUID]]:
    async with maker() as session:
        counter = await session.get(ParticipationEventCounterModel, event_id)
        users = set(
            await session.scalars(
                select(ParticipationModel.user_id).where(
                    ParticipationModel.event_id == event_id, ParticipationModel.status == "going"
                )
            )
        )
    assert counter is not None
    return counter.going_count, users


@_async_test
async def test_two_simultaneous_leaves_promote_the_queue_through_the_worker(
    integration_settings: object, integration_session_maker: SessionMaker
) -> None:
    now = utc_now()
    event = _at(_event(uuid4(), uuid4(), capacity=3, policy="open"), now + timedelta(days=3))
    await _seed_counter(integration_session_maker, event)
    leavers, waiting = [uuid4(), uuid4()], [uuid4(), uuid4(), uuid4()]
    for user_id in leavers:
        async with integration_session_maker() as session:
            await _join(session, event).execute(user_id, event.event_id)
    for offset, user_id in enumerate(waiting):  # distinct times: the queue order is fixed
        async with integration_session_maker() as session:
            state = await _join_waitlist(session, event, now + timedelta(seconds=offset)).execute(
                user_id, event.event_id
            )
        assert state.relation is Relation.WAITLISTED

    async def leave(user_id: UUID) -> None:
        async with integration_session_maker() as session:
            await _leave(session, event, utc_now()).execute(user_id, event.event_id)

    await asyncio.gather(*(leave(user_id) for user_id in leavers))
    async with OutboxHarness(
        integration_settings, events=build_event_registry(), jobs=build_module_jobs()
    ) as harness:
        await harness.run_until_idle()

    going_count, going = await _going(integration_session_maker, event.event_id)
    assert going_count == 2
    assert going == set(waiting[:2])  # queue order: the first two waiting users
    names = await _outbox_names(integration_session_maker)
    assert names.count("participations.waitlist.promoted") == 2
    assert names.count("participations.participation.ended") == 2


@_async_test
async def test_the_priority_entry_goes_first_and_a_frozen_event_promotes_nobody(
    integration_session_maker: SessionMaker,
) -> None:
    now = utc_now()
    event = _at(_event(uuid4(), uuid4(), capacity=2, policy="approval"), now + timedelta(days=3))
    await _seed_counter(integration_session_maker, event, joinable=False)
    early, approved, request_id = uuid4(), uuid4(), uuid4()
    async with integration_session_maker() as session:
        session.add(
            WaitlistEntryModel(
                event_id=event.event_id, user_id=early, created_at=now - timedelta(hours=2)
            )
        )
        session.add(
            ParticipationModel(
                id=request_id,
                event_id=event.event_id,
                user_id=approved,
                status="pending",
                join_path="approval",
                requested_at=now - timedelta(hours=1),
                decision="approved",
                decided_at=now,
                created_at=now - timedelta(hours=1),
            )
        )
        await session.flush()
        session.add(
            WaitlistEntryModel(
                event_id=event.event_id,
                user_id=approved,
                participation_id=request_id,
                is_priority=True,
                created_at=now,
            )
        )
        await session.commit()

    async def promote() -> int:
        async with integration_session_maker() as session:
            promoted = await PromoteWaitlistUseCase(
                SqlAlchemyParticipationRepository(session),
                OutboxStore(session, build_event_registry()),
                clock=lambda: now,
            ).execute(event.event_id)
            await session.commit()
            return promoted

    assert await promote() == 0  # frozen
    async with integration_session_maker() as session:
        counter = await session.get(ParticipationEventCounterModel, event.event_id)
        assert counter is not None
        counter.joinable = True
        await session.commit()
    assert await promote() == 1

    going_count, going = await _going(integration_session_maker, event.event_id)
    async with integration_session_maker() as session:
        request = await session.get(ParticipationModel, request_id)
        promoted_payload = await session.scalar(
            select(OutboxEventModel.payload).where(
                OutboxEventModel.name == "participations.waitlist.promoted"
            )
        )
    assert (going_count, going) == (1, {approved})
    assert request is not None and request.status == "going"
    assert promoted_payload is not None and promoted_payload["request_id"] == str(request_id)


@_async_test
async def test_waitlist_entry_and_exit_follow_the_contract(
    integration_session_maker: SessionMaker,
) -> None:
    now = utc_now()
    event = _at(_event(uuid4(), uuid4(), capacity=2, policy="open"), now + timedelta(days=3))
    approval = _at(_event(uuid4(), uuid4(), capacity=2, policy="approval"), event.start_at)
    await _seed_counter(integration_session_maker, event)
    await _seed_counter(integration_session_maker, approval)
    member, waiter = uuid4(), uuid4()
    maker = integration_session_maker

    def join_waitlist(target: EventFacts, user_id: UUID):
        return lambda session: _join_waitlist(session, target, now).execute(
            user_id, target.event_id
        )

    assert await _code(maker, join_waitlist(event, waiter)) == "EVENT_NOT_FULL"
    assert await _code(maker, join_waitlist(approval, waiter)) == "WAITLIST_REQUIRES_REQUEST"
    async with maker() as session:
        await _join(session, event).execute(member, event.event_id)
    assert await _code(maker, join_waitlist(event, member)) == "ALREADY_PARTICIPATING"
    async with maker() as session:
        state = await _join_waitlist(session, event, now).execute(waiter, event.event_id)
    assert state.waitlist is not None and state.waitlist.position == 1
    assert await _code(maker, join_waitlist(event, waiter)) == "ALREADY_WAITLISTED"

    async with maker() as session:
        left = await _leave_waitlist(session, event, now).execute(waiter, event.event_id)
    assert left.relation is Relation.NONE
    assert (
        await _code(
            maker,
            lambda session: _leave_waitlist(session, event, now).execute(waiter, event.event_id),
        )
        == "NOT_WAITLISTED"
    )


@_async_test
async def test_a_late_leave_is_flagged_unless_the_event_changed_within_a_day(
    integration_session_maker: SessionMaker,
) -> None:
    now = utc_now()
    start = now + timedelta(hours=1)
    plain = _at(_event(uuid4(), uuid4(), capacity=5, policy="open"), start)
    changed = _at(_event(uuid4(), uuid4(), capacity=5, policy="open"), start)
    await _seed_counter(integration_session_maker, plain)
    await _seed_counter(
        integration_session_maker, changed, last_material_change_at=now - timedelta(hours=3)
    )
    user_id = uuid4()
    for target in (plain, changed):
        async with integration_session_maker() as session:
            await _join(session, target).execute(user_id, target.event_id)
        async with integration_session_maker() as session:
            await _leave(session, target, now).execute(user_id, target.event_id)

    async with integration_session_maker() as session:
        flags = dict(
            (
                await session.execute(
                    select(ParticipationModel.event_id, ParticipationModel.late_withdrawal)
                )
            )
            .tuples()
            .all()
        )
        after_change = {
            row["event_id"]: row["after_organizer_change"]
            for row in await session.scalars(
                select(OutboxEventModel.payload).where(
                    OutboxEventModel.name == "participations.participation.ended"
                )
            )
        }
    assert flags == {plain.event_id: True, changed.event_id: False}
    assert after_change == {str(plain.event_id): False, str(changed.event_id): True}
    assert (
        await _code(
            integration_session_maker,
            lambda session: _leave(session, plain, start).execute(user_id, plain.event_id),
        )
        == "NOT_PARTICIPATING"
    )
