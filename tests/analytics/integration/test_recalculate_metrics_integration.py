"""`analytics.recalculate_metrics` on PostgreSQL (story 22-5), with a stub
`AttendanceMetricsReader`: the job's own session lists, each week and the final step commit in
sessions of their own."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.attendance_records import RecordingStatus
from app.common.events.jobs import JobDefinition
from app.core.database import SqlAlchemyUnitOfWork
from app.modules.analytics.application.jobs.recalculate_metrics import (
    RECALCULATE_METRICS_CRON,
    RECALCULATE_METRICS_JOB_NAME,
    recalculate_metrics_job,
)
from app.modules.analytics.domain.entities import EventMetric
from app.modules.analytics.infrastructure.persistence.sqlalchemy_event_metric_repository import (
    SqlAlchemyEventMetricRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_metrics_state_repository import (
    SqlAlchemyMetricsStateRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_weekly_metric_repository import (
    SqlAlchemyWeeklyMetricRepository,
)
from tests.analytics.fakes import (
    RUN_AT,
    WEEK,
    WRITTEN_AT,
    FakeEventReader,
    StubAttendanceMetricsReader,
    listed_metrics,
    make_event_metric,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


class _FailingSaveRepository(SqlAlchemyEventMetricRepository):
    """Fails the save of one event after the earlier saves of its week reached the database."""

    failing_event_id: UUID

    async def save(self, metric: EventMetric) -> None:
        if metric.event_id == self.failing_event_id:
            raise RuntimeError("database error")
        await super().save(metric)


def _failing_for(event_id: UUID) -> Callable[[AsyncSession], SqlAlchemyEventMetricRepository]:
    def build(session: AsyncSession) -> SqlAlchemyEventMetricRepository:
        repository = _FailingSaveRepository(session)
        repository.failing_event_id = event_id
        return repository

    return build


def _job(
    reader: StubAttendanceMetricsReader,
    event_metrics_for: Callable[
        [AsyncSession], SqlAlchemyEventMetricRepository
    ] = SqlAlchemyEventMetricRepository,
) -> JobDefinition:
    return recalculate_metrics_job(
        readers_for=lambda _session: reader,
        event_metrics_for=event_metrics_for,
        weekly_metrics_for=SqlAlchemyWeeklyMetricRepository,
        state_for=SqlAlchemyMetricsStateRepository,
        events_for=lambda _session: FakeEventReader(),
        unit_of_work_for=SqlAlchemyUnitOfWork,
        clock=lambda: RUN_AT,
    )


async def _run(maker: SessionMaker, job: JobDefinition) -> None:
    async with maker() as session:
        await job.handler(session, {})
        await session.commit()


async def _seed(maker: SessionMaker, metric: EventMetric, week_value: int) -> None:
    async with maker() as session:
        await SqlAlchemyEventMetricRepository(session).save(metric)
        await SqlAlchemyWeeklyMetricRepository(session).save(WEEK, week_value, WRITTEN_AT)
        await session.commit()


async def _state(maker: SessionMaker) -> datetime | None:
    async with maker() as session:
        value: datetime | None = await session.scalar(
            text("SELECT last_recalculated_at FROM analytics_metrics_state WHERE id = 1")
        )
        return value


def test_the_job_is_a_daily_0330_almaty_cron() -> None:
    job = _job(StubAttendanceMetricsReader())

    assert job.name == RECALCULATE_METRICS_JOB_NAME == "analytics.recalculate_metrics"
    assert job.cron == RECALCULATE_METRICS_CRON == "30 22 * * *"


@_async_test
async def test_a_run_reconciles_rows_and_weeks_and_sets_the_state(
    integration_session_maker: SessionMaker,
) -> None:
    corrected = make_event_metric(updated_at=WRITTEN_AT)  # 3 of 4, week 4
    absent = make_event_metric(
        start_at=corrected.start_at - timedelta(weeks=2), updated_at=WRITTEN_AT
    )
    await _seed(integration_session_maker, corrected, 4)
    async with integration_session_maker() as session:
        await SqlAlchemyEventMetricRepository(session).save(absent)
        await session.commit()
    reader = StubAttendanceMetricsReader(
        [listed_metrics(corrected, records=2, confirmations=3)], weeks={WEEK: 3}
    )

    await _run(integration_session_maker, _job(reader))

    async with integration_session_maker() as session:
        metrics = SqlAlchemyEventMetricRepository(session)
        stored = await metrics.get(corrected.event_id)
        assert stored is not None
        assert (stored.participant_records, stored.attendance_rate_percent) == (2, 67)
        assert stored.updated_at == RUN_AT
        assert await metrics.get(absent.event_id) == absent
        assert await SqlAlchemyWeeklyMetricRepository(session).get(WEEK) == 3
    assert await _state(integration_session_maker) == RUN_AT


@_async_test
async def test_a_status_change_reaches_the_closed_week(
    integration_session_maker: SessionMaker,
) -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)
    await _seed(integration_session_maker, row, 4)
    reader = StubAttendanceMetricsReader(
        [listed_metrics(row, status=RecordingStatus.NOT_RECORDED, records=0)]
    )

    await _run(integration_session_maker, _job(reader))

    async with integration_session_maker() as session:
        stored = await SqlAlchemyEventMetricRepository(session).get(row.event_id)
        assert stored is not None
        assert (stored.author_record, stored.attendance_rate_percent) == (False, None)
        assert await SqlAlchemyWeeklyMetricRepository(session).get(WEEK) == 0


@_async_test
async def test_a_failing_reader_writes_nothing(integration_session_maker: SessionMaker) -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)
    await _seed(integration_session_maker, row, 4)

    with pytest.raises(ConnectionError):
        await _run(integration_session_maker, _job(StubAttendanceMetricsReader(fail=True)))

    async with integration_session_maker() as session:
        assert await SqlAlchemyEventMetricRepository(session).get(row.event_id) == row
        assert await SqlAlchemyWeeklyMetricRepository(session).get(WEEK) == 4
    assert await _state(integration_session_maker) is None


@_async_test
async def test_the_state_repository_overwrites_the_single_row(
    integration_session_maker: SessionMaker,
) -> None:
    for at in (WRITTEN_AT, RUN_AT):
        async with integration_session_maker() as session:
            await SqlAlchemyMetricsStateRepository(session).set_last_recalculated_at(at)
            await session.commit()

    assert await _state(integration_session_maker) == RUN_AT
    async with integration_session_maker() as session:
        count = await session.scalar(text("SELECT count(*) FROM analytics_metrics_state"))
    assert count == 1


@_async_test
async def test_a_failing_week_keeps_its_rows_and_the_other_weeks_commit(
    integration_session_maker: SessionMaker,
) -> None:
    first_id, failing_id = sorted([uuid4(), uuid4()])
    first = make_event_metric(event_id=first_id, updated_at=WRITTEN_AT)
    failing = make_event_metric(event_id=failing_id, updated_at=WRITTEN_AT)
    other = make_event_metric(start_at=first.start_at - timedelta(weeks=1), updated_at=WRITTEN_AT)
    other_week = WEEK - timedelta(weeks=1)
    await _seed(integration_session_maker, first, 8)
    async with integration_session_maker() as session:
        await SqlAlchemyEventMetricRepository(session).save(failing)
        await SqlAlchemyEventMetricRepository(session).save(other)
        await session.commit()
    reader = StubAttendanceMetricsReader(
        [
            listed_metrics(first, records=1),
            listed_metrics(failing, records=1),
            listed_metrics(other, records=1),
        ]
    )

    await _run(integration_session_maker, _job(reader, _failing_for(failing_id)))

    async with integration_session_maker() as session:
        metrics = SqlAlchemyEventMetricRepository(session)
        weekly = SqlAlchemyWeeklyMetricRepository(session)
        assert await metrics.get(first_id) == first  # its save was rolled back
        assert await weekly.get(WEEK) == 8
        reconciled = await metrics.get(other.event_id)
        assert reconciled is not None
        assert reconciled.participant_records == 1
        assert await weekly.get(other_week) == 2
    assert await _state(integration_session_maker) is None
