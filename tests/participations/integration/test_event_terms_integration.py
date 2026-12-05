"""Event terms, start processing and the events reactions over PostgreSQL (BRQ-05 R3, R6, A7, A8,
AC8, AC10; BRQ-06 R9): `apply_event_terms` creates the counter, refuses a capacity below the
going participants without writing, and requests promotion on an increase; the start job
expires requests and closes the Waitlist once; the cancelled and changed consumers run through
the real worker."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.clock import utc_now
from app.common.contracts.event_facts import EventFacts
from app.common.contracts.participation_terms import CapacityBelowParticipantsError
from app.core.dependencies import build_event_registry, get_participation_terms_service
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.participations.application.subscribers import event_terms_subscribers
from app.modules.participations.application.use_cases.process_event_start import (
    ProcessEventStartUseCase,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    AttendanceConfirmationModel,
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
    _event,
    _Events,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


async def _outbox(maker: SessionMaker, event_id: UUID) -> list[str]:
    async with maker() as session:
        rows = await session.scalars(
            select(OutboxEventModel.name)
            .where(OutboxEventModel.payload["event_id"].astext == str(event_id))
            .order_by(OutboxEventModel.name)
        )
        return list(rows)


async def _seed(
    maker: SessionMaker, event_id: UUID, start_at: datetime, *, going: int = 0, capacity: int = 4
) -> dict[str, UUID]:
    """A counter with `going` participants, an undecided request, a request approved while full
    with its priority entry, and a plain waiting entry."""
    ids = {"pending": uuid4(), "approved": uuid4(), "waiting": uuid4(), "confirmed": uuid4()}
    async with maker() as session:
        session.add(
            ParticipationEventCounterModel(
                event_id=event_id,
                organizer_id=uuid4(),
                capacity=capacity,
                going_count=going,
                start_at=start_at,
                end_at=start_at + timedelta(hours=2),
                joinable=True,
            )
        )
        for index in range(going):
            participation_id = uuid4()
            user_id = ids["confirmed"] if index == 0 else uuid4()
            session.add(
                ParticipationModel(
                    id=participation_id,
                    event_id=event_id,
                    user_id=user_id,
                    status="going",
                    join_path="open",
                    joined_at=start_at - timedelta(days=2),
                )
            )
            await session.flush()
            if index == 0:
                session.add(
                    AttendanceConfirmationModel(
                        participation_id=participation_id,
                        event_id=event_id,
                        user_id=user_id,
                        status="confirmed",
                        source="user",
                        confirmed_at=start_at - timedelta(hours=3),
                    )
                )
        request_id = uuid4()
        session.add(
            ParticipationModel(
                event_id=event_id,
                user_id=ids["pending"],
                status="pending",
                join_path="approval",
                requested_at=start_at - timedelta(days=1),
            )
        )
        session.add(
            ParticipationModel(
                id=request_id,
                event_id=event_id,
                user_id=ids["approved"],
                status="pending",
                join_path="approval",
                requested_at=start_at - timedelta(days=1),
                decision="approved",
                decided_at=start_at - timedelta(days=1),
            )
        )
        await session.flush()
        session.add(
            WaitlistEntryModel(
                event_id=event_id,
                user_id=ids["approved"],
                participation_id=request_id,
                is_priority=True,
                created_at=start_at - timedelta(days=1),
            )
        )
        session.add(
            WaitlistEntryModel(
                event_id=event_id, user_id=ids["waiting"], created_at=start_at - timedelta(days=2)
            )
        )
        await session.commit()
    return ids


async def _statuses(maker: SessionMaker, event_id: UUID) -> tuple[list[str], list[str]]:
    async with maker() as session:
        requests = await session.scalars(
            select(ParticipationModel.expiry_reason).where(
                ParticipationModel.event_id == event_id, ParticipationModel.status == "expired"
            )
        )
        entries = await session.scalars(
            select(WaitlistEntryModel.close_reason).where(
                WaitlistEntryModel.event_id == event_id, WaitlistEntryModel.status == "closed"
            )
        )
        return sorted(str(item) for item in requests), sorted(str(item) for item in entries)


@_async_test
async def test_apply_event_terms_creates_refuses_and_promotes_on_an_increase(
    integration_session_maker: SessionMaker,
) -> None:
    terms = get_participation_terms_service()
    event_id, organizer_id = uuid4(), uuid4()
    start_at = utc_now() + timedelta(days=3)

    async with integration_session_maker() as session:
        audience = await terms.apply_event_terms(
            session, event_id, organizer_id, 3, start_at, start_at + timedelta(hours=2), None
        )
        await session.commit()
    assert audience.joined_user_ids == ()
    assert await _outbox(integration_session_maker, event_id) == [
        "job:participations.process_event_start"
    ]

    async with integration_session_maker() as session:
        counter = await session.get(ParticipationEventCounterModel, event_id)
        assert counter is not None
        counter.going_count = 2
        await session.commit()

    async with integration_session_maker() as session:
        with pytest.raises(CapacityBelowParticipantsError):
            await terms.apply_event_terms(
                session, event_id, organizer_id, 2, start_at, start_at + timedelta(hours=2), None
            )
        await session.rollback()

    changed_at = utc_now()
    async with integration_session_maker() as session:
        await terms.apply_event_terms(
            session,
            event_id,
            organizer_id,
            5,
            start_at + timedelta(hours=1),
            start_at + timedelta(hours=3),
            changed_at,
        )
        await session.commit()

    async with integration_session_maker() as session:
        counter = await session.get(ParticipationEventCounterModel, event_id)
    assert counter is not None
    assert (counter.capacity, counter.going_count) == (5, 2)
    assert counter.start_at == start_at + timedelta(hours=1)
    assert counter.last_material_change_at == changed_at
    assert await _outbox(integration_session_maker, event_id) == [
        "job:participations.process_event_start",
        "job:participations.process_event_start",
        "job:participations.promote_waitlist",
    ]


@_async_test
async def test_the_start_job_expires_requests_and_closes_the_waitlist_once(
    integration_session_maker: SessionMaker,
) -> None:
    now = utc_now()
    event_id = uuid4()
    start_at = now - timedelta(minutes=1)
    ids = await _seed(integration_session_maker, event_id, start_at, going=2)
    event: EventFacts = _event(event_id, uuid4(), capacity=4, policy="approval")

    async def run(scheduled: datetime | None) -> bool:
        async with integration_session_maker() as session:
            done = await ProcessEventStartUseCase(
                SqlAlchemyParticipationRepository(session),
                _Events(event),
                OutboxStore(session, build_event_registry()),
                clock=lambda: now,
            ).execute(event_id, scheduled)
            await session.commit()
            return done

    assert await run(start_at + timedelta(hours=1)) is False  # a run of a moved start
    assert await run(start_at) is True
    assert await run(None) is False

    assert await _statuses(integration_session_maker, event_id) == (
        ["event_started", "event_started"],
        ["event_started", "event_started"],
    )
    async with integration_session_maker() as session:
        counter = await session.get(ParticipationEventCounterModel, event_id)
        snapshot = await session.scalar(
            select(OutboxEventModel.payload).where(
                OutboxEventModel.name == "participations.event.start_snapshotted"
            )
        )
        closed = await session.scalars(
            select(OutboxEventModel.payload).where(
                OutboxEventModel.name == "participations.waitlist.closed",
                OutboxEventModel.payload["event_id"].astext == str(event_id),
            )
        )
        request_ids = {payload["user_id"]: payload["request_id"] for payload in closed}
    assert counter is not None and counter.going_count_at_start == 2
    assert snapshot is not None
    assert (snapshot["going_count"], snapshot["confirmed_count"], snapshot["capacity"]) == (2, 1, 4)
    assert request_ids[str(ids["waiting"])] is None
    assert request_ids[str(ids["approved"])] is not None
    # The approved-while-full request closes through its entry only (Q-PARTICIPATIONS-4).
    assert await _outbox(integration_session_maker, event_id) == [
        "participations.event.start_snapshotted",
        "participations.join_request.expired",
        "participations.waitlist.closed",
        "participations.waitlist.closed",
    ]


@_async_test
async def test_the_cancelled_and_changed_consumers_close_the_queue_and_reset_confirmations(
    integration_session_maker: SessionMaker, integration_settings: object
) -> None:
    now = utc_now()
    cancelled_event, changed_event = uuid4(), uuid4()
    await _seed(integration_session_maker, cancelled_event, now + timedelta(days=2))
    ids = await _seed(integration_session_maker, changed_event, now + timedelta(hours=10), going=2)
    registry = build_event_registry()

    async with OutboxHarness(
        integration_settings,
        events=registry,
        jobs=(),
        subscribers=event_terms_subscribers(
            SqlAlchemyParticipationRepository, lambda session: OutboxStore(session, registry)
        ),
    ) as harness:
        await harness.emit(
            cancelled_event,
            name="events.event.cancelled",
            version=2,
            payload={"event_id": str(cancelled_event), "cancelled_at": now.isoformat()},
        )
        await harness.emit(
            changed_event,
            name="events.event.changed",
            version=2,
            payload={
                "event_id": str(changed_event),
                "schedule_or_place_changed": True,
                "changed_at": now.isoformat(),
            },
        )
        await harness.run_until_idle()

    assert await _statuses(integration_session_maker, cancelled_event) == (
        ["event_cancelled", "event_cancelled"],
        ["event_cancelled", "event_cancelled"],
    )
    async with integration_session_maker() as session:
        counter = await session.get(ParticipationEventCounterModel, cancelled_event)
        reset = await session.scalar(
            select(OutboxEventModel.payload).where(
                OutboxEventModel.name == "participations.confirmation.reset"
            )
        )
        statuses = list(
            await session.scalars(
                select(AttendanceConfirmationModel.status).where(
                    AttendanceConfirmationModel.event_id == changed_event
                )
            )
        )
    assert counter is not None and counter.cancelled_at == now
    assert statuses == ["reset"]
    assert reset is not None and reset["user_ids"] == [str(ids["confirmed"])]
