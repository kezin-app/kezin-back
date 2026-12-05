"""The metric repositories on PostgreSQL (story 22-4): one real-database test per method."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.analytics.domain.entities import EventMetric, WeekEventCounts
from app.modules.analytics.domain.enums import MetricRecordingStatus
from app.modules.analytics.infrastructure.persistence.sqlalchemy_event_metric_repository import (
    SqlAlchemyEventMetricRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_weekly_metric_repository import (
    SqlAlchemyWeeklyMetricRepository,
)
from tests.analytics.fakes import NOW, START_AT, WEEK, make_event_metric

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
_PROBE = text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))")


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


async def _store(maker: SessionMaker, *metrics: EventMetric) -> None:
    async with maker() as session:
        repository = SqlAlchemyEventMetricRepository(session)
        for metric in metrics:
            await repository.save(metric)
        await session.commit()


async def _get(maker: SessionMaker, metric: EventMetric) -> EventMetric | None:
    async with maker() as session:
        return await SqlAlchemyEventMetricRepository(session).get(metric.event_id)


async def _assert_lock_held(
    maker: SessionMaker, key: str, take: Callable[[AsyncSession], Any]
) -> None:
    async with maker() as holder:
        await take(holder)
        async with maker() as contender:
            assert (await contender.execute(_PROBE, {"key": key})).scalar_one() is False
            assert (await contender.execute(_PROBE, {"key": f"{key}-other"})).scalar_one()
            await contender.rollback()
        await holder.commit()
    async with maker() as contender:
        assert (await contender.execute(_PROBE, {"key": key})).scalar_one() is True
        await contender.rollback()


@_async_test
async def test_save_inserts_a_row_and_get_reads_it_back(
    integration_session_maker: SessionMaker,
) -> None:
    pending = make_event_metric(
        recording_status=MetricRecordingStatus.PENDING,
        participant_records=0,
        author_record=False,
        confirmations=None,
        attendance_rate_percent=None,
    )
    await _store(integration_session_maker, pending)

    assert await _get(integration_session_maker, pending) == pending
    assert await _get(integration_session_maker, make_event_metric()) is None


@_async_test
async def test_save_overwrites_every_column_of_an_existing_row(
    integration_session_maker: SessionMaker,
) -> None:
    original = make_event_metric()
    await _store(integration_session_maker, original)
    changed = replace(
        original,
        start_at=START_AT + timedelta(days=7),
        week_start=WEEK + timedelta(days=7),
        recording_status=MetricRecordingStatus.NOT_RECORDED,
        participant_records=0,
        author_record=False,
        confirmations=0,
        attendance_rate_percent=None,
        participants_at_start=None,
        capacity=20,
        fill_rate_percent=None,
        updated_at=NOW + timedelta(hours=1),
    )
    await _store(integration_session_maker, changed)

    assert await _get(integration_session_maker, original) == changed


@_async_test
async def test_delete_returns_the_deleted_row_and_none_for_a_missing_one(
    integration_session_maker: SessionMaker,
) -> None:
    deleted, kept = make_event_metric(), make_event_metric()
    await _store(integration_session_maker, deleted, kept)

    async with integration_session_maker() as session:
        repository = SqlAlchemyEventMetricRepository(session)
        assert await repository.delete(deleted.event_id) == deleted
        assert await repository.delete(deleted.event_id) is None
        await session.commit()

    assert await _get(integration_session_maker, deleted) is None
    assert await _get(integration_session_maker, kept) == kept


@_async_test
async def test_list_week_counts_lists_every_event_of_that_week_only(
    integration_session_maker: SessionMaker,
) -> None:
    recorded = make_event_metric(participant_records=4, author_record=True)
    not_recorded = make_event_metric(
        recording_status=MetricRecordingStatus.NOT_RECORDED,
        participant_records=0,
        author_record=False,
    )
    next_week = make_event_metric(start_at=START_AT + timedelta(days=7))
    await _store(integration_session_maker, recorded, not_recorded, next_week)

    async with integration_session_maker() as session:
        counts = await SqlAlchemyEventMetricRepository(session).list_week_counts(WEEK)

    assert sorted(counts, key=lambda item: item.participant_records) == [
        WeekEventCounts(MetricRecordingStatus.NOT_RECORDED, 0, False),
        WeekEventCounts(MetricRecordingStatus.RECORDED, 4, True),
    ]


@_async_test
async def test_lock_event_holds_the_event_lock_until_the_transaction_ends(
    integration_session_maker: SessionMaker,
) -> None:
    event_id = uuid4()
    await _assert_lock_held(
        integration_session_maker,
        f"analytics.event_metrics:{event_id}",
        lambda session: SqlAlchemyEventMetricRepository(session).lock_event(event_id),
    )


@_async_test
async def test_weekly_save_inserts_then_overwrites_and_get_reads_it(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        repository = SqlAlchemyWeeklyMetricRepository(session)
        assert await repository.get(WEEK) is None
        await repository.save(WEEK, 7, NOW)
        await session.commit()
    async with integration_session_maker() as session:
        repository = SqlAlchemyWeeklyMetricRepository(session)
        await repository.save(WEEK, 3, NOW + timedelta(hours=1))
        await session.commit()

    async with integration_session_maker() as session:
        assert await SqlAlchemyWeeklyMetricRepository(session).get(WEEK) == 3
        updated_at = await session.scalar(
            text("SELECT updated_at FROM analytics_weekly_metrics WHERE week_start = :week"),
            {"week": WEEK},
        )
    assert updated_at == NOW + timedelta(hours=1)


@_async_test
async def test_lock_week_holds_the_week_lock_until_the_transaction_ends(
    integration_session_maker: SessionMaker,
) -> None:
    await _assert_lock_held(
        integration_session_maker,
        f"analytics.weekly_metrics:{WEEK.isoformat()}",
        lambda session: SqlAlchemyWeeklyMetricRepository(session).lock_week(WEEK),
    )
