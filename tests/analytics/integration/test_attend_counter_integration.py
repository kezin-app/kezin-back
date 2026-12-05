"""The server-side `attend` counter through the real attendances producer, the outbox and the
worker (CAP-3; BRQ-14 R13, A11, AC14; Q-ANALYTICS-1; producer-consumer).

Attendances' own code writes the records and their `attendances.record.created` /
`record.removed` rows: the Organizer's automatic record (`CreateAuthorRecordUseCase`), check-off
records (`apply_attendance_record`) and a removal (`remove_attendance_record`). The worker runtime
delivers them to the subscribers `build_subscribers()` composes, which read the real events
`EventReader` and write `analytics_daily_counters` over PostgreSQL."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.attendances_events import RECORD_CREATED, RECORD_REMOVED
from app.core.dependencies import (
    build_event_registry,
    build_module_jobs,
    build_subscribers,
    event_reader_for,
)
from app.core.outbox.delivery import MAX_ATTEMPTS, DeliveryOutcome, EventDelivery
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.analytics.application.subscribers.attend import (
    COUNT_ATTEND_ON_RECORD_CREATED_SUBSCRIBER,
    COUNT_ATTEND_ON_RECORD_REMOVED_SUBSCRIBER,
)
from app.modules.analytics.domain.entities import DailyCounterKey
from app.modules.analytics.domain.enums import CounterName
from app.modules.analytics.domain.exceptions import AttendCounterNotYetVisibleError
from app.modules.analytics.infrastructure.persistence.sqlalchemy_daily_counter_repository import (
    SqlAlchemyDailyCounterRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import DailyCounterModel
from app.modules.attendances.application.operations.apply_attendance_record_operation import (
    RecordMethodCommand,
    apply_attendance_record,
)
from app.modules.attendances.application.operations.remove_attendance_record_operation import (
    RemoveRecordCommand,
    remove_attendance_record,
)
from app.modules.attendances.application.use_cases.create_author_record import (
    CreateAuthorRecordUseCase,
)
from app.modules.attendances.domain.enums import AttendanceMethod, CorrectionActorKind
from app.modules.attendances.infrastructure.persistence.sqlalchemy_attendance_record_repository import (  # noqa: E501
    SqlAlchemyAttendanceRecordRepository,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_event_state_repository import (
    SqlAlchemyAttendanceEventStateRepository,
)
from app.modules.events.domain.enums import EventType
from tests.factories.events import seed_event
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
# 20:00 UTC two days ago is 01:00 of the next day in Asia/Almaty (UTC+5): the counter row is
# booked on that Almaty day, not on the UTC day of the start.
START = (datetime.now(UTC) - timedelta(days=2)).replace(hour=20, minute=0, second=0, microsecond=0)
ALMATY_START_DAY = START.date() + timedelta(days=1)


class Meetup:
    """A published private meetup that started two days ago, with attendances' state row."""

    def __init__(self, event_id: UUID, organizer_id: UUID, category_id: UUID) -> None:
        self.event_id = event_id
        self.organizer_id = organizer_id
        self.category_id = category_id

    @property
    def attend_key(self) -> DailyCounterKey:
        return DailyCounterKey(
            day=ALMATY_START_DAY,
            name=CounterName.ATTEND,
            category_id=self.category_id,
            event_type="private",
        )


async def _publish_meetup(maker: SessionMaker) -> Meetup:
    async with maker() as session:
        event = await seed_event(
            session, audience=EventType.PRIVATE, start_at=START, end_at=START + timedelta(hours=3)
        )
        await SqlAlchemyAttendanceEventStateRepository(session).insert_if_absent(
            event_id=event.id,
            organizer_id=event.organizer_id,
            start_at=event.start_at,
            end_at=event.end_at,
            now=datetime.now(UTC),
        )
        await session.commit()
        return Meetup(event.id, event.organizer_id, event.category_id)


async def _author_record(maker: SessionMaker, meetup: Meetup) -> None:
    async with maker() as session:
        created = await CreateAuthorRecordUseCase(
            SqlAlchemyAttendanceEventStateRepository(session),
            SqlAlchemyAttendanceRecordRepository(session),
            event_reader_for(session),
            OutboxStore(session, build_event_registry()),
        ).execute(meetup.event_id)
        await session.commit()
    assert created is True


async def _check_off(maker: SessionMaker, meetup: Meetup, user_ids: list[UUID]) -> None:
    async with maker() as session:
        records = SqlAlchemyAttendanceRecordRepository(session)
        outbox = OutboxStore(session, build_event_registry())
        for user_id in user_ids:
            await apply_attendance_record(
                records,
                outbox,
                RecordMethodCommand(
                    event_id=meetup.event_id,
                    user_id=user_id,
                    method=AttendanceMethod.CHECKOFF,
                    actor_id=meetup.organizer_id,
                    actor_kind=CorrectionActorKind.ORGANIZER,
                ),
                datetime.now(UTC),
            )
        await session.commit()


async def _untick(maker: SessionMaker, meetup: Meetup, user_id: UUID) -> None:
    async with maker() as session:
        records = SqlAlchemyAttendanceRecordRepository(session)
        record = await records.get_active(meetup.event_id, user_id)
        assert record is not None
        await remove_attendance_record(
            records,
            OutboxStore(session, build_event_registry()),
            RemoveRecordCommand(
                record=record,
                actor_id=meetup.organizer_id,
                actor_kind=CorrectionActorKind.ORGANIZER,
            ),
            datetime.now(UTC),
        )
        await session.commit()


async def _attend_rows(maker: SessionMaker) -> list[DailyCounterModel]:
    async with maker() as session:
        statement = select(DailyCounterModel).where(
            DailyCounterModel.name == CounterName.ATTEND.value
        )
        return list((await session.scalars(statement)).all())


async def _outbox_ids(maker: SessionMaker, name: str) -> list[UUID]:
    async with maker() as session:
        statement = select(OutboxEventModel.outbox_id).where(OutboxEventModel.name == name)
        return list((await session.scalars(statement)).all())


def _harness(settings: Any) -> OutboxHarness:
    return OutboxHarness(
        settings,
        events=build_event_registry(),
        subscribers=build_subscribers(),
        jobs=build_module_jobs(),
    )


async def _analytics_dead_letters(harness: OutboxHarness) -> int:
    return int(
        await harness.scalar(
            "SELECT count(*) FROM outbox_dead_letters WHERE subscriber LIKE 'analytics.%'"
        )
    )


def test_the_organizer_record_plus_four_marked_participants_add_four_and_a_removal_subtracts_one(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    maker = integration_session_maker
    participants = [uuid4() for _ in range(4)]

    async def scenario() -> tuple[list[DailyCounterModel], list[DailyCounterModel], Meetup]:
        meetup = await _publish_meetup(maker)
        await _author_record(maker, meetup)
        await _check_off(maker, meetup, participants)
        async with _harness(integration_settings) as harness:
            await harness.run_until_idle()
            after_marking = await _attend_rows(maker)
            await _untick(maker, meetup, participants[0])
            await harness.run_until_idle()
            assert await _analytics_dead_letters(harness) == 0
        return after_marking, await _attend_rows(maker), meetup

    after_marking, after_removal, meetup = asyncio.run(scenario())

    [marked] = after_marking
    assert marked.count == 4  # the Organizer's automatic record is not counted (BRQ-14 R13)
    assert (marked.day, marked.category_id, marked.event_type) == (
        ALMATY_START_DAY,
        meetup.category_id,
        "private",
    )
    assert (marked.platform, marked.app_version, marked.screen) == (None, None, None)
    [removed] = after_removal
    assert (removed.id, removed.count) == (marked.id, 3)


def test_a_repeated_delivery_of_one_outbox_row_counts_once(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    maker = integration_session_maker

    async def scenario() -> tuple[DeliveryOutcome, DeliveryOutcome, int]:
        meetup = await _publish_meetup(maker)
        await _check_off(maker, meetup, [uuid4()])
        [created_id] = await _outbox_ids(maker, RECORD_CREATED)
        delivery = EventDelivery(
            maker,
            _harness(integration_settings).subscribers,  # registry only; no worker started
        )
        first, second = [
            await delivery.deliver(
                subscriber=COUNT_ATTEND_ON_RECORD_CREATED_SUBSCRIBER,
                outbox_id=created_id,
                event_name=RECORD_CREATED,
                previous_attempts=0,
            )
            for _ in range(2)
        ]
        [row] = await _attend_rows(maker)
        return first, second, row.count

    first, second, count = asyncio.run(scenario())

    assert (first, second, count) == (DeliveryOutcome.DELIVERED, DeliveryOutcome.DUPLICATE, 1)


def test_a_removal_delivered_before_its_creation_is_retried_and_ends_at_zero(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    """The two events go to two subscribers, so the platform does not order them (D-ANL-3-2):
    a removal applied first fails without a change, the creation adds 1, the retry subtracts it."""
    maker = integration_session_maker
    participant = uuid4()

    async def scenario() -> tuple[list[Any], list[DailyCounterModel]]:
        meetup = await _publish_meetup(maker)
        await _check_off(maker, meetup, [participant])
        await _untick(maker, meetup, participant)
        [created_id] = await _outbox_ids(maker, RECORD_CREATED)
        [removed_id] = await _outbox_ids(maker, RECORD_REMOVED)
        delivery = EventDelivery(maker, _harness(integration_settings).subscribers)

        async def removal(previous_attempts: int) -> DeliveryOutcome:
            return await delivery.deliver(
                subscriber=COUNT_ATTEND_ON_RECORD_REMOVED_SUBSCRIBER,
                outbox_id=removed_id,
                event_name=RECORD_REMOVED,
                previous_attempts=previous_attempts,
            )

        outcomes: list[Any] = []
        try:
            await removal(0)
        except AttendCounterNotYetVisibleError as error:
            outcomes.append(type(error))
        outcomes.append(await _attend_rows(maker))
        outcomes.append(
            await delivery.deliver(
                subscriber=COUNT_ATTEND_ON_RECORD_CREATED_SUBSCRIBER,
                outbox_id=created_id,
                event_name=RECORD_CREATED,
                previous_attempts=0,
            )
        )
        outcomes.append(await removal(1))
        return outcomes, await _attend_rows(maker)

    outcomes, rows = asyncio.run(scenario())

    assert outcomes == [
        AttendCounterNotYetVisibleError,
        [],
        DeliveryOutcome.DELIVERED,
        DeliveryOutcome.DELIVERED,
    ]
    [row] = rows
    assert row.count == 0


def test_a_removal_that_never_finds_its_count_is_dead_lettered_at_the_retry_limit(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    """A record counted by nothing (created before these subscribers existed) is not taken below
    zero: its removal is dead-lettered visibly on the last attempt."""
    maker = integration_session_maker
    participant = uuid4()

    async def scenario() -> tuple[DeliveryOutcome, list[DailyCounterModel], int]:
        meetup = await _publish_meetup(maker)
        await _check_off(maker, meetup, [participant])
        await _untick(maker, meetup, participant)
        [removed_id] = await _outbox_ids(maker, RECORD_REMOVED)
        outcome = await EventDelivery(maker, _harness(integration_settings).subscribers).deliver(
            subscriber=COUNT_ATTEND_ON_RECORD_REMOVED_SUBSCRIBER,
            outbox_id=removed_id,
            event_name=RECORD_REMOVED,
            previous_attempts=MAX_ATTEMPTS - 1,
        )
        async with maker() as session:
            dead = await session.scalar(
                text("SELECT count(*) FROM outbox_dead_letters WHERE subscriber = :name"),
                {"name": COUNT_ATTEND_ON_RECORD_REMOVED_SUBSCRIBER},
            )
        return outcome, await _attend_rows(maker), int(dead or 0)

    outcome, rows, dead = asyncio.run(scenario())

    assert (outcome, rows, dead) == (DeliveryOutcome.DEAD_LETTERED, [], 1)


def test_the_repository_upserts_on_the_dimension_index_and_subtracts_only_down_to_zero(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    category_id = uuid4()
    attend = DailyCounterKey(
        day=date(2026, 12, 11),
        name=CounterName.ATTEND,
        category_id=category_id,
        event_type="public",
    )
    other_type = DailyCounterKey(
        day=date(2026, 12, 11),
        name=CounterName.ATTEND,
        category_id=category_id,
        event_type="private",
    )
    now = datetime.now(UTC)

    async def scenario() -> tuple[list[bool], dict[str, int]]:
        async with maker() as session:
            counters = SqlAlchemyDailyCounterRepository(session)
            await counters.add(attend, 1, now=now)
            await counters.add(attend, 2, now=now)
            await counters.add(other_type, 1, now=now)
            outcomes = [
                await counters.subtract_if_possible(attend, 2, now=now),
                await counters.subtract_if_possible(attend, 2, now=now),
                await counters.subtract_if_possible(
                    DailyCounterKey(day=date(2026, 12, 12), name=CounterName.ATTEND), 1, now=now
                ),
            ]
            await session.commit()
        rows = await _attend_rows(maker)
        return outcomes, {str(row.event_type): row.count for row in rows}

    outcomes, counts = asyncio.run(scenario())

    assert outcomes == [True, False, False]
    assert counts == {"public": 1, "private": 1}
