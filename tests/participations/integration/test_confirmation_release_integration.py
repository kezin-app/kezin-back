"""Attendance Confirmation and the release of unconfirmed participants over PostgreSQL (BRQ-05
S4, R7, R8, AC9, AC11): confirmation inside and outside the window, idempotent; the release
frees the unconfirmed seats, never as a late withdrawal, and promotes the Waitlist in the same
transaction; the roster and the headcount follow."""

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.event_facts import EventFacts
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.core.database import SqlAlchemyUnitOfWork
from app.core.dependencies import build_event_registry
from app.core.outbox.store import OutboxStore
from app.modules.participations.application.dto import MyParticipationDto
from app.modules.participations.application.use_cases.confirm_attendance import (
    ConfirmAttendanceUseCase,
)
from app.modules.participations.application.use_cases.get_organizer_stats import (
    GetOrganizerStatsUseCase,
)
from app.modules.participations.application.use_cases.list_roster import ListRosterUseCase
from app.modules.participations.application.use_cases.release_unconfirmed import (
    ReleaseUnconfirmedUseCase,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyParticipationRepository,
)
from tests.participations.integration.test_join_event_integration import (
    NOW,
    START,
    _async_test,
    _event,
    _Events,
    _join,
)
from tests.participations.integration.test_organizer_decisions_integration import (
    _event_outbox,
    _People,
)
from tests.participations.integration.test_waitlist_integration import (
    _code,
    _going,
    _join_waitlist,
    _seed_counter,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
ROSTER = BaseListRequest(
    page_number=1, limit=20, sorting_method=SortingMethod.ASC, sort_key="joined_at"
)


def _confirm(session: AsyncSession, event: EventFacts, now: datetime) -> ConfirmAttendanceUseCase:
    return ConfirmAttendanceUseCase(
        SqlAlchemyParticipationRepository(session),
        _Events(event),
        OutboxStore(session, build_event_registry()),
        SqlAlchemyUnitOfWork(session),
        clock=lambda: now,
    )


def _release(session: AsyncSession, event: EventFacts, now: datetime) -> ReleaseUnconfirmedUseCase:
    return ReleaseUnconfirmedUseCase(
        SqlAlchemyParticipationRepository(session),
        _Events(event),
        OutboxStore(session, build_event_registry()),
        SqlAlchemyUnitOfWork(session),
        clock=lambda: now,
    )


@_async_test
async def test_confirmation_only_inside_the_window_and_once(
    integration_session_maker: SessionMaker,
) -> None:
    event = _event(uuid4(), uuid4(), capacity=3, policy="open")
    await _seed_counter(integration_session_maker, event)
    user_id = uuid4()
    async with integration_session_maker() as session:
        await _join(session, event).execute(user_id, event.event_id)

    def confirm_at(now: datetime) -> Callable[[AsyncSession], Awaitable[MyParticipationDto]]:
        return lambda session: _confirm(session, event, now).execute(user_id, event.event_id)

    assert await _code(integration_session_maker, confirm_at(NOW)) == "CONFIRMATION_WINDOW_NOT_OPEN"
    assert await _code(integration_session_maker, confirm_at(START)) == "CONFIRMATION_WINDOW_CLOSED"
    stranger = uuid4()
    assert (
        await _code(
            integration_session_maker,
            lambda session: _confirm(session, event, START - timedelta(hours=1)).execute(
                stranger, event.event_id
            ),
        )
        == "NOT_PARTICIPATING"
    )
    for _ in range(2):  # idempotent
        async with integration_session_maker() as session:
            state = await confirm_at(START - timedelta(hours=1))(session)
        assert state.confirmation is not None
        assert state.confirmation.status.value == "confirmed"
    names = await _event_outbox(integration_session_maker, event.event_id)
    assert names.count("participations.confirmation.confirmed") == 1


@_async_test
async def test_release_frees_unconfirmed_seats_and_promotes_in_the_same_transaction(
    integration_session_maker: SessionMaker,
) -> None:
    organizer = uuid4()
    event = _event(uuid4(), organizer, capacity=4, policy="open")
    await _seed_counter(integration_session_maker, event)
    confirmed, unconfirmed_a, unconfirmed_b, waiting = uuid4(), uuid4(), uuid4(), uuid4()
    for user_id in (confirmed, unconfirmed_a, unconfirmed_b):
        async with integration_session_maker() as session:
            await _join(session, event).execute(user_id, event.event_id)
    async with integration_session_maker() as session:
        await _join_waitlist(session, event, NOW).execute(waiting, event.event_id)
    async with integration_session_maker() as session:
        await _confirm(session, event, START - timedelta(hours=3)).execute(
            confirmed, event.event_id
        )

    assert (
        await _code(
            integration_session_maker,
            lambda session: _release(session, event, START - timedelta(hours=3)).execute(
                organizer, event.event_id
            ),
        )
        == "RELEASE_NOT_YET_ALLOWED"
    )
    assert (
        await _code(
            integration_session_maker,
            lambda session: _release(session, event, START - timedelta(hours=1)).execute(
                confirmed, event.event_id
            ),
        )
        == "NOT_EVENT_ORGANIZER"
    )
    async with integration_session_maker() as session:
        result = await _release(session, event, START - timedelta(hours=1)).execute(
            organizer, event.event_id
        )
    assert (result.released_count, result.promoted_count) == (2, 1)

    going_count, going = await _going(integration_session_maker, event.event_id)
    assert going_count == 2
    assert going == {confirmed, waiting}
    async with integration_session_maker() as session:
        released = (
            await session.execute(
                select(ParticipationModel.end_reason, ParticipationModel.late_withdrawal).where(
                    ParticipationModel.event_id == event.event_id,
                    ParticipationModel.user_id.in_([unconfirmed_a, unconfirmed_b]),
                )
            )
        ).all()
    assert sorted(released) == [("released", False), ("released", False)]

    async with integration_session_maker() as session:
        repository = SqlAlchemyParticipationRepository(session)
        stats = await GetOrganizerStatsUseCase(repository, _Events(event)).execute(
            organizer, event.event_id
        )
        roster = await ListRosterUseCase(repository, _Events(event), _People()).execute(
            organizer, event.event_id, ROSTER, confirmation_status="none"
        )
    assert (stats.going_count, stats.confirmed_count, stats.unconfirmed_count) == (2, 1, 1)
    assert (stats.seats_left, stats.waitlist_count) == (1, 0)
    assert [item.person.user_id for item in roster.items] == [waiting]
