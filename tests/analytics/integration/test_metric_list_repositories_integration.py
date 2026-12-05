"""The list reads of the metric repositories on PostgreSQL (story 22-7), including the whole-period
read without a page that the CSV export (story 22-8) uses."""

import asyncio
from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.analytics.domain.entities import (
    EventMetric,
    EventMetricFilter,
    MetricsOrder,
    MetricsPeriod,
    MetricsWindow,
    WeeklyMetric,
)
from app.modules.analytics.domain.enums import EventType
from app.modules.analytics.infrastructure.persistence.sqlalchemy_event_metric_repository import (
    SqlAlchemyEventMetricRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_metrics_state_repository import (
    SqlAlchemyMetricsStateRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import MetricsStateModel
from app.modules.analytics.infrastructure.persistence.sqlalchemy_weekly_metric_repository import (
    SqlAlchemyWeeklyMetricRepository,
)
from tests.analytics.fakes import NOW, make_event_metric

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
PERIOD = MetricsPeriod(date(2026, 12, 1), date(2026, 12, 7))


async def _store(maker: SessionMaker, *metrics: EventMetric) -> None:
    async with maker() as session:
        repository = SqlAlchemyEventMetricRepository(session)
        for metric in metrics:
            await repository.save(metric)
        await session.commit()


def test_list_metrics_without_a_limit_reads_every_matching_row_in_order(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario() -> None:
        early = make_event_metric(start_at=datetime(2026, 12, 1, 5, 0, tzinfo=UTC))
        late = make_event_metric(start_at=datetime(2026, 12, 7, 18, 0, tzinfo=UTC))
        private = replace(
            make_event_metric(start_at=datetime(2026, 12, 3, 5, 0, tzinfo=UTC)),
            type=EventType.PRIVATE,
        )
        outside = make_event_metric(start_at=datetime(2026, 12, 7, 19, 0, tzinfo=UTC))
        await _store(integration_session_maker, early, late, private, outside)

        async with integration_session_maker() as session:
            repository = SqlAlchemyEventMetricRepository(session)
            every, every_total = await repository.list_metrics(
                EventMetricFilter(period=PERIOD),
                MetricsOrder("start_at", descending=False),
                MetricsWindow(),
            )
            public_page, public_total = await repository.list_metrics(
                EventMetricFilter(period=PERIOD, event_type=EventType.PUBLIC),
                MetricsOrder("start_at", descending=True),
                MetricsWindow(offset=1, limit=1),
            )

        assert every == [early, private, late]
        assert every_total == 3
        assert public_page == [early]
        assert public_total == 2

    asyncio.run(scenario())


def test_list_metrics_breaks_ties_by_event_id(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario() -> None:
        same = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
        metrics = [make_event_metric(event_id=uuid4(), start_at=same) for _ in range(3)]
        await _store(integration_session_maker, *metrics)

        async with integration_session_maker() as session:
            rows, _ = await SqlAlchemyEventMetricRepository(session).list_metrics(
                EventMetricFilter(period=PERIOD),
                MetricsOrder("start_at", descending=True),
                MetricsWindow(),
            )

        assert [row.event_id for row in rows] == sorted(metric.event_id for metric in metrics)

    asyncio.run(scenario())


def test_list_weeks_reads_the_mondays_of_the_period_with_and_without_a_limit(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario() -> None:
        async with integration_session_maker() as session:
            weekly = SqlAlchemyWeeklyMetricRepository(session)
            for week_start, value in (
                (date(2026, 11, 30), 1),
                (date(2026, 12, 7), 2),
                (date(2026, 12, 14), 3),
            ):
                await weekly.save(week_start, value, NOW)
            await session.commit()

        async with integration_session_maker() as session:
            weekly = SqlAlchemyWeeklyMetricRepository(session)
            every, total = await weekly.list_weeks(
                PERIOD, MetricsOrder("week_start", descending=True), MetricsWindow()
            )
            first_only, _ = await weekly.list_weeks(
                MetricsPeriod(date(2026, 11, 30), date(2026, 12, 14)),
                MetricsOrder("week_start", descending=False),
                MetricsWindow(offset=0, limit=1),
            )

        assert every == [WeeklyMetric(date(2026, 12, 7), 2, NOW)]
        assert total == 1
        assert first_only == [WeeklyMetric(date(2026, 11, 30), 1, NOW)]

    asyncio.run(scenario())


def test_last_recalculated_at_is_none_without_a_state_row_and_read_from_it(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario() -> None:
        async with integration_session_maker() as session:
            assert (
                await SqlAlchemyMetricsStateRepository(session).get_last_recalculated_at() is None
            )
            session.add(MetricsStateModel(id=1, last_recalculated_at=NOW))
            await session.commit()

        async with integration_session_maker() as session:
            assert await SqlAlchemyMetricsStateRepository(session).get_last_recalculated_at() == NOW

    asyncio.run(scenario())
