"""Scanner join over PostgreSQL (BRQ-05 A13, AC16; BRQ-06 A2): `join_and_confirm` writes a going
participation with a scanner confirmation and both outbox events on the caller's session without
committing, and the refusals create no request and no Waitlist entry."""

import asyncio
import functools
from collections.abc import Callable, Coroutine, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.eligibility import ParticipantEligibility
from app.common.contracts.event_facts import EventFacts
from app.common.contracts.event_join_rights import JoinRight
from app.common.contracts.scanner_join import ScannerJoinRefusal, ScannerJoinRefused
from app.core.dependencies import build_event_registry
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    AttendanceConfirmationModel,
    ParticipationEventCounterModel,
    ParticipationModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyParticipationRepository,
)
from app.modules.participations.public.scanner_join_service import (
    ParticipationsScannerJoinService,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
# The service reads the real clock; the scan lands inside the confirmation window.
NOW = datetime.now(UTC)
START = NOW + timedelta(minutes=30)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def _event(*, capacity: int, policy: str, kind: str = "public") -> EventFacts:
    return EventFacts(
        event_id=uuid4(),
        organizer_id=uuid4(),
        type=kind,  # type: ignore[arg-type]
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
        first_published_at=NOW - timedelta(days=3),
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


def _service(session: AsyncSession, event: EventFacts) -> ParticipationsScannerJoinService:
    return ParticipationsScannerJoinService(
        session,
        participations_for=SqlAlchemyParticipationRepository,
        events_for=lambda _: _Events(event),  # type: ignore[arg-type,return-value]
        eligibility_for=lambda _: _Eligibility(),
        blocks_for=lambda _: _NoBlocks(),  # type: ignore[arg-type,return-value]
        join_rights_for=lambda _: _NoJoinRight(),
        outbox_for=lambda on: OutboxStore(on, build_event_registry()),
    )


async def _seed_counter(maker: SessionMaker, event: EventFacts, *, going: int = 0) -> None:
    async with maker() as session:
        session.add(
            ParticipationEventCounterModel(
                event_id=event.event_id,
                organizer_id=event.organizer_id,
                capacity=event.capacity,
                start_at=event.start_at,
                end_at=event.end_at,
                joinable=True,
                going_count=going,
            )
        )
        await session.commit()


async def _rows(maker: SessionMaker, event: EventFacts) -> tuple[int, int, list[str]]:
    async with maker() as session:
        participations = await session.scalar(
            select(func.count())
            .select_from(ParticipationModel)
            .where(ParticipationModel.event_id == event.event_id)
        )
        confirmations = await session.scalar(
            select(func.count())
            .select_from(AttendanceConfirmationModel)
            .where(AttendanceConfirmationModel.event_id == event.event_id)
        )
        names = list(
            await session.scalars(
                select(OutboxEventModel.name)
                .where(OutboxEventModel.payload["event_id"].astext == str(event.event_id))
                .order_by(OutboxEventModel.name)
            )
        )
    return participations or 0, confirmations or 0, names


@_async_test
async def test_join_and_confirm_writes_on_the_callers_session_and_commits_nothing(
    integration_session_maker: SessionMaker,
) -> None:
    event = _event(capacity=5, policy="open")
    user_id = uuid4()
    await _seed_counter(integration_session_maker, event)

    async with integration_session_maker() as session:
        service = _service(session, event)
        assert (await service.check(event.event_id, user_id)).eligible is True
        await service.join_and_confirm(session, event.event_id, user_id)
        await session.rollback()
    assert await _rows(integration_session_maker, event) == (0, 0, [])

    async with integration_session_maker() as session:
        participation_id = await _service(session, event).join_and_confirm(
            session, event.event_id, user_id
        )
        await session.commit()

    async with integration_session_maker() as session:
        participation = await session.get(ParticipationModel, participation_id)
        counter = await session.get(ParticipationEventCounterModel, event.event_id)
        source = await session.scalar(
            select(AttendanceConfirmationModel.source).where(
                AttendanceConfirmationModel.participation_id == participation_id
            )
        )
    assert participation is not None
    assert (participation.status, participation.join_path) == ("going", "scanner")
    assert source == "scanner"
    assert counter is not None and counter.going_count == 1
    assert await _rows(integration_session_maker, event) == (
        1,
        1,
        ["participations.confirmation.confirmed", "participations.participation.joined"],
    )


@pytest.mark.parametrize(
    ("capacity", "going", "policy", "refusal"),
    [
        (5, 0, "approval", ScannerJoinRefusal.APPROVAL_ONLY),
        (2, 1, "open", ScannerJoinRefusal.EVENT_FULL),
    ],
)
@_async_test
async def test_a_refused_scanner_join_writes_nothing(
    integration_session_maker: SessionMaker,
    capacity: int,
    going: int,
    policy: str,
    refusal: ScannerJoinRefusal,
) -> None:
    event = _event(capacity=capacity, policy=policy)
    user_id = uuid4()
    await _seed_counter(integration_session_maker, event, going=going)

    async with integration_session_maker() as session:
        service = _service(session, event)
        assert (await service.check(event.event_id, user_id)).refusal is refusal
        with pytest.raises(ScannerJoinRefused) as refused:
            await service.join_and_confirm(session, event.event_id, user_id)
        await session.commit()

    assert refused.value.refusal is refusal
    assert await _rows(integration_session_maker, event) == (0, 0, [])


@_async_test
async def test_a_scan_of_a_private_event_without_a_join_right_says_an_invitation_is_needed(
    integration_session_maker: SessionMaker,
) -> None:
    event = _event(capacity=5, policy="open", kind="private")
    user_id = uuid4()
    await _seed_counter(integration_session_maker, event)

    async with integration_session_maker() as session:
        service = _service(session, event)
        check = await service.check(event.event_id, user_id)
        with pytest.raises(ScannerJoinRefused) as refused:
            await service.join_and_confirm(session, event.event_id, user_id)
        await session.commit()

    assert check.refusal is ScannerJoinRefusal.JOIN_RIGHT_REQUIRED
    assert refused.value.refusal is ScannerJoinRefusal.JOIN_RIGHT_REQUIRED
    assert await _rows(integration_session_maker, event) == (0, 0, [])
