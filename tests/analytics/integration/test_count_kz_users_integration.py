"""`analytics.count_kz_users` on PostgreSQL (analytics story 22-6; BRQ-13 S4 steps 1-2, A13, AC10).

The first test runs the job through the real worker with the real auth `ActiveUserCountReader`
over `auth_user_activity_days`. That reader refuses days outside auth's 35-day window measured
on the real clock, so the tick is the current time. The 80 001 case uses a stub reader.
"""

import asyncio
import functools
import logging
from collections.abc import Callable, Coroutine
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.clock import utc_now
from app.common.contracts.active_users import KzActiveUserCount
from app.core.database import SqlAlchemyUnitOfWork
from app.core.dependencies import (
    build_event_registry,
    build_module_jobs,
    build_subscribers,
    get_staff_alert_service,
)
from app.modules.analytics.application.jobs import COUNT_KZ_USERS_JOB_NAME, count_kz_users_job
from app.modules.analytics.domain.rules.kz_counts import analytics_day, previous_month
from app.modules.analytics.infrastructure.persistence.sqlalchemy_kz_count_repository import (
    SqlAlchemyKzCountRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import (
    DailyCounterModel,
    KzDailyCountModel,
    KzMonthlyCountModel,
    ThresholdAlertModel,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import UserActivityDayModel
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


async def _staff_alerts(maker: SessionMaker) -> list[str]:
    """The staff alert types the notifications module stored (story 20-12)."""
    async with maker() as session:
        return list(await session.scalars(text("SELECT alert_type FROM notification_staff_alerts")))


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


async def _rows(maker: SessionMaker, model: Any) -> list[Any]:
    async with maker() as session:
        return list((await session.scalars(select(model))).all())


async def _seed(maker: SessionMaker, day: date) -> None:
    async with maker() as session:
        for is_kz in (True, True, True, False):
            session.add(UserActivityDayModel(day=day, user_id=uuid4(), is_kz=is_kz))
        # A KZ user of the day before: not counted on `day`.
        session.add(UserActivityDayModel(day=day - timedelta(days=1), user_id=uuid4(), is_kz=True))
        for platform, count in (("ios", 4), ("android", 5)):
            session.add(
                DailyCounterModel(
                    day=day, name="screen_view", platform=platform, screen="guest_feed", count=count
                )
            )
        session.add(DailyCounterModel(day=day, name="screen_view", screen="feed", count=100))
        await session.commit()


@_async_test
async def test_the_worker_writes_yesterday_and_the_week_before_from_the_auth_activity_table(
    integration_settings: Any,
    integration_session_maker: SessionMaker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    maker = integration_session_maker
    tick = utc_now()
    today = analytics_day(tick)
    yesterday = today - timedelta(days=1)
    await _seed(maker, yesterday)

    with caplog.at_level(logging.INFO):
        async with OutboxHarness(
            integration_settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            await harness.runtime.job_app.tasks[COUNT_KZ_USERS_JOB_NAME].defer_async(
                timestamp=int(tick.timestamp())
            )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    daily = {row.day: row for row in await _rows(maker, KzDailyCountModel)}
    assert sorted(daily) == [yesterday - timedelta(days=n) for n in range(7, -1, -1)]
    assert (daily[yesterday].count, daily[yesterday].guest_estimate) == (3, 3)
    assert daily[yesterday].method_version == "auth-activity-v1"
    assert (
        daily[yesterday - timedelta(days=1)].count,
        daily[yesterday - timedelta(days=1)].guest_estimate,
    ) == (1, None)
    assert {row.count for day, row in daily.items() if day < yesterday - timedelta(days=1)} == {0}
    if today.day == 1:
        months = [row.month for row in await _rows(maker, KzMonthlyCountModel)]
        assert months == [yesterday.strftime("%Y-%m")]
    elif previous_month(today) is None:
        assert await _rows(maker, KzMonthlyCountModel) == []
    assert await _rows(maker, ThresholdAlertModel) == []
    assert await _staff_alerts(maker) == []
    assert "analytics_kz_users_counted days_counted=8 days_failed=0" in caplog.text


class _StubReader:
    async def count_kz_active_users(self, day: date) -> KzActiveUserCount:
        return KzActiveUserCount(count=80_001, method_version="stub-v1")

    async def count_kz_active_users_in_month(self, month: str) -> int:
        return 80_001


@_async_test
async def test_80001_users_write_one_alert_and_a_second_run_sends_none(
    integration_session_maker: SessionMaker, caplog: pytest.LogCaptureFixture
) -> None:
    maker = integration_session_maker
    first_run = datetime(2026, 12, 5, 19, 15, tzinfo=UTC)
    now = {"at": first_run}
    job = count_kz_users_job(
        counts_for=SqlAlchemyKzCountRepository,
        readers_for=lambda session: _StubReader(),
        unit_of_work_for=SqlAlchemyUnitOfWork,
        alerts=get_staff_alert_service(),
        clock=lambda: now["at"],
    )

    with caplog.at_level(logging.WARNING):
        for run_at in (first_run, first_run + timedelta(days=1)):
            now["at"] = run_at
            async with maker() as session:
                await job.handler(session, {"timestamp": int(run_at.timestamp())})
                await session.commit()

    alerts = await _rows(maker, ThresholdAlertModel)
    assert [(a.kind, a.measured_value, a.alerted_at) for a in alerts] == [
        ("daily_users_80000", Decimal("80001.00"), first_run)
    ]
    assert await _staff_alerts(maker) == ["daily_users_threshold"]
    # 2026-12-06 and 2026-12-07 (Almaty) runs: 2026-11-28 to 2026-12-06 written once each.
    daily = await _rows(maker, KzDailyCountModel)
    assert len(daily) == 9
    assert {row.count for row in daily} == {80_001}
