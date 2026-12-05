import asyncio
import logging
from collections.abc import AsyncIterator, Collection, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.active_users import KzActiveUserCount
from app.modules.analytics.application.jobs import (
    COUNT_KZ_USERS_CRON,
    COUNT_KZ_USERS_JOB_NAME,
    count_kz_users_job,
)
from app.modules.analytics.application.use_cases.count_kz_users import CountKzUsersUseCase
from app.modules.analytics.domain.entities import KzDailyCount
from tests.audits.fakes import FakeStaffAlerts

NOW = datetime(2026, 12, 15, 19, 20, tzinfo=UTC)
TODAY = date(2026, 12, 16)  # Almaty date of NOW
YESTERDAY = TODAY - timedelta(days=1)
SESSION = cast(AsyncSession, object())


class FakeCounts:
    def __init__(self) -> None:
        self.daily: dict[date, KzDailyCount] = {}
        self.monthly: dict[str, tuple[int, Decimal, str]] = {}
        self.alerts: list[tuple[str, Decimal, datetime]] = []
        self.guest_views: dict[date, int] = {}
        self.locks = 0

    async def list_daily_days(self, first: date, last: date) -> Collection[date]:
        return {day for day in self.daily if first <= day <= last}

    async def sum_counter(self, day: date, name: str, screen: str) -> int | None:
        assert (name, screen) == ("screen_view", "guest_feed")
        return self.guest_views.get(day)

    async def upsert_daily(self, count: KzDailyCount, computed_at: datetime) -> None:
        self.daily[count.day] = count

    async def list_daily(self, first: date, last: date) -> Sequence[KzDailyCount]:
        return [self.daily[day] for day in sorted(self.daily) if first <= day <= last]

    async def list_latest_daily_counts(self, limit: int) -> Sequence[int]:
        return [self.daily[day].count for day in sorted(self.daily, reverse=True)[:limit]]

    async def has_monthly(self, month: str) -> bool:
        return month in self.monthly

    async def upsert_monthly(
        self,
        month: str,
        unique_users: int,
        average_daily: Decimal,
        method_version: str,
        computed_at: datetime,
    ) -> None:
        self.monthly[month] = (unique_users, average_daily, method_version)

    async def lock_alerts(self) -> None:
        self.locks += 1

    async def get_last_alerted_at(self, kind: str) -> datetime | None:
        return max((at for k, _, at in self.alerts if k == kind), default=None)

    async def add_alert(self, kind: str, measured_value: Decimal, alerted_at: datetime) -> None:
        self.alerts.append((kind, measured_value, alerted_at))


class FakeReader:
    def __init__(self, count: int = 5, *, failing: Collection[date] = ()) -> None:
        self.count = count
        self.failing = set(failing)
        self.expired: set[date] = set()
        self.days: list[date] = []
        self.months: list[str] = []

    async def count_kz_active_users(self, day: date) -> KzActiveUserCount:
        self.days.append(day)
        if day in self.expired:
            raise ValueError(f"{day} is outside the 35-day activity window")
        if day in self.failing:
            raise RuntimeError("database gone")
        return KzActiveUserCount(count=self.count, method_version="auth-activity-v1")

    async def count_kz_active_users_in_month(self, month: str) -> int:
        self.months.append(month)
        return 42


class FakeUnitOfWork:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class Stack:
    def __init__(self, reader: FakeReader | None = None) -> None:
        self.counts = FakeCounts()
        self.reader = reader or FakeReader()
        self.unit_of_work = FakeUnitOfWork()
        self.alerts = FakeStaffAlerts()
        self.sessions = 0
        self.now = NOW

    @asynccontextmanager
    async def new_session(self) -> AsyncIterator[AsyncSession]:
        self.sessions += 1
        yield SESSION

    def use_case(self) -> CountKzUsersUseCase:
        return CountKzUsersUseCase(
            self.counts,
            self.unit_of_work,
            self.new_session,
            counts_for=lambda session: self.counts,
            readers_for=lambda session: self.reader,
            unit_of_work_for=lambda session: self.unit_of_work,
            alerts=self.alerts,
            clock=lambda: self.now,
        )

    def run(self, today: date = TODAY) -> Any:
        return asyncio.run(self.use_case().execute(today))

    def fill(self, count: int, days: int = 30, end: date = YESTERDAY) -> None:
        for offset in range(days):
            day = end - timedelta(days=offset)
            self.counts.daily[day] = KzDailyCount(day, count, None, "auth-activity-v1")


def test_job_runs_daily_at_00_15_almaty() -> None:
    job = count_kz_users_job(
        counts_for=lambda session: FakeCounts(),
        readers_for=lambda session: FakeReader(),
        unit_of_work_for=lambda session: FakeUnitOfWork(),
        alerts=FakeStaffAlerts(),
    )
    assert (job.name, job.cron) == (COUNT_KZ_USERS_JOB_NAME, COUNT_KZ_USERS_CRON)
    assert (job.name, job.cron) == ("analytics.count_kz_users", "15 19 * * *")


def test_job_refuses_a_session_without_an_engine() -> None:
    job = count_kz_users_job(
        counts_for=lambda session: FakeCounts(),
        readers_for=lambda session: FakeReader(),
        unit_of_work_for=lambda session: FakeUnitOfWork(),
        alerts=FakeStaffAlerts(),
    )
    session = cast(AsyncSession, type("Unbound", (), {"bind": None})())
    with pytest.raises(RuntimeError, match="bound to an engine"):
        asyncio.run(job.handler(session, {}))


def test_yesterday_and_the_missing_days_of_the_week_before_are_counted_each_in_its_own_session(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stack = Stack(FakeReader(count=7))
    stack.fill(3, days=7, end=YESTERDAY - timedelta(days=1))
    del stack.counts.daily[YESTERDAY - timedelta(days=3)]
    stack.counts.guest_views[YESTERDAY] = 10

    with caplog.at_level(logging.INFO):
        outcome = stack.run()

    assert stack.reader.days == [YESTERDAY - timedelta(days=3), YESTERDAY]
    assert stack.counts.daily[YESTERDAY] == KzDailyCount(YESTERDAY, 7, 3, "auth-activity-v1")
    assert stack.counts.daily[YESTERDAY - timedelta(days=3)].guest_estimate is None
    assert (outcome.days_counted, outcome.days_failed, outcome.month_written) == (2, 0, None)
    assert not outcome.alerted
    # Listing, two days, the alert check.
    assert stack.sessions == 3
    assert stack.unit_of_work.commits == 2
    assert "analytics_kz_users_counted days_counted=2 days_failed=0" in caplog.text


def test_a_failing_day_is_logged_and_the_other_days_are_still_counted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken, expired = YESTERDAY - timedelta(days=2), YESTERDAY - timedelta(days=7)
    stack = Stack(FakeReader(failing={broken}))
    stack.reader.expired = {expired}

    with caplog.at_level(logging.INFO):
        outcome = stack.run()

    assert set(stack.counts.daily) == {
        YESTERDAY - timedelta(days=n) for n in range(8) if n not in (2, 7)
    }
    assert (outcome.days_counted, outcome.days_failed) == (6, 2)
    assert f"analytics_kz_day_failed day={broken} error=RuntimeError" in caplog.text
    assert f"analytics_kz_day_failed day={expired} error=ValueError" in caplog.text
    warnings = [r for r in caplog.records if r.message.startswith("analytics_kz_users_counted")]
    assert warnings[0].levelno == logging.WARNING


def test_on_the_first_the_previous_month_is_written_with_the_mean_of_its_daily_rows() -> None:
    stack = Stack(FakeReader(count=13))
    first = date(2026, 12, 1)
    stack.counts.daily[date(2026, 11, 2)] = KzDailyCount(date(2026, 11, 2), 10, None, "old-v0")
    stack.counts.daily[date(2026, 10, 31)] = KzDailyCount(date(2026, 10, 31), 999, None, "x")

    outcome = stack.run(first)

    # November rows: the 2nd (10), the 23rd to the 29th (13, caught up) and the 30th (13).
    assert stack.reader.months == ["2026-11"]
    november = [r.count for d, r in stack.counts.daily.items() if d.month == 11]
    assert len(november) == 9
    assert stack.counts.monthly["2026-11"] == (42, Decimal("12.67"), "auth-activity-v1")
    assert outcome.month_written == "2026-11"


def test_a_last_day_counted_late_rewrites_the_month_and_a_later_run_leaves_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    last_day = date(2026, 11, 30)
    stack = Stack(FakeReader(count=10, failing={last_day}))

    with caplog.at_level(logging.ERROR):
        on_the_first = stack.run(date(2026, 12, 1))
    assert f"analytics_kz_day_failed day={last_day} error=RuntimeError" in caplog.text
    assert on_the_first.month_written == "2026-11"
    assert stack.counts.monthly["2026-11"][1] == Decimal("10.00")

    stack.reader.failing.clear()
    stack.reader.count = 31
    on_the_second = stack.run(date(2026, 12, 2))
    assert on_the_second.month_written == "2026-11"
    # 2026-11-23 to 2026-11-29 at 10, 2026-11-30 at 31.
    assert stack.counts.monthly["2026-11"][1] == Decimal("12.63")

    assert stack.run(date(2026, 12, 3)).month_written is None
    assert stack.reader.months == ["2026-11", "2026-11"]


def test_a_month_missing_after_the_first_is_written_until_the_eighth() -> None:
    stack = Stack(FakeReader(count=4))
    stack.fill(4, days=40, end=date(2026, 12, 7))

    assert stack.run(date(2026, 12, 8)).month_written == "2026-11"
    assert stack.counts.monthly["2026-11"] == (42, Decimal("4.00"), "auth-activity-v1")
    del stack.counts.monthly["2026-11"]
    assert stack.run(date(2026, 12, 9)).month_written is None
    assert stack.counts.monthly == {}


def test_a_month_auth_no_longer_holds_is_skipped(caplog: pytest.LogCaptureFixture) -> None:
    stack = Stack(FakeReader(count=4))
    stack.fill(4, days=40, end=date(2026, 12, 7))

    async def expired(month: str) -> int:
        raise ValueError("2026-11-01 is outside the 35-day activity window")

    stack.reader.count_kz_active_users_in_month = expired  # type: ignore[method-assign]
    with caplog.at_level(logging.WARNING):
        outcome = stack.run(date(2026, 12, 8))

    assert outcome.month_written is None
    assert stack.counts.monthly == {}
    assert "analytics_kz_month_not_counted month=2026-11" in caplog.text


def test_a_month_without_daily_rows_is_not_written(caplog: pytest.LogCaptureFixture) -> None:
    stack = Stack(FakeReader(failing={date(2026, 11, n) for n in range(23, 31)}))

    with caplog.at_level(logging.WARNING):
        outcome = stack.run(date(2026, 12, 1))

    assert stack.counts.monthly == {}
    assert outcome.month_written is None
    assert "analytics_kz_month_skipped month=2026-11 reason=no_daily_rows" in caplog.text


def test_80001_alerts_once_and_a_second_run_does_not_alert_again() -> None:
    stack = Stack(FakeReader(count=80_001))
    stack.fill(80_001)

    first = stack.run()
    stack.now = NOW + timedelta(days=1)
    second = stack.run(TODAY + timedelta(days=1))

    assert (first.alerted, second.alerted) == (True, False)
    assert stack.counts.alerts == [("daily_users_80000", Decimal("80001.00"), NOW)]
    assert stack.alerts.sent == [
        {
            "alert_type": "daily_users_threshold",
            "roles": ("super_admin", "admin"),
            "object_type": None,
            "object_id": None,
            "params": {"user_count": "80001"},
        }
    ]
    assert stack.counts.locks == 2


def test_the_alert_repeats_after_30_days() -> None:
    stack = Stack(FakeReader(count=90_000))
    stack.fill(90_000)
    stack.counts.alerts.append(("daily_users_80000", Decimal("85000"), NOW - timedelta(days=30)))

    assert stack.run().alerted
    assert len(stack.alerts.sent) == 1


def test_the_average_of_exactly_80000_does_not_alert() -> None:
    stack = Stack(FakeReader(count=80_000))
    stack.fill(80_000, days=40)
    stack.counts.daily[YESTERDAY - timedelta(days=35)] = replace(
        stack.counts.daily[YESTERDAY - timedelta(days=35)], count=10_000_000
    )

    assert not stack.run().alerted
    assert stack.alerts.sent == []
    assert stack.counts.alerts == []


def test_a_failing_alert_send_rolls_back_and_raises_for_a_retry() -> None:
    stack = Stack(FakeReader(count=80_001))

    async def broken(*args: object) -> None:
        raise RuntimeError("alerts down")

    stack.alerts.send = broken  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="alerts down"):
        stack.run()
    assert stack.unit_of_work.rollbacks >= 2  # listing + alert check
