"""An in-memory `KzCountRepository` for the regulator dashboard tests: days and numbers only."""

from collections.abc import Collection, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal

from app.modules.analytics.domain.entities import KzDailyCount, StoredKzDailyCount

COMPUTED_AT = datetime(2026, 12, 5, 19, 15, tzinfo=UTC)
METHOD = "auth-activity-v1"


class InMemoryKzCounts:
    def __init__(
        self,
        daily: Sequence[StoredKzDailyCount] = (),
        monthly: dict[str, int] | None = None,
        *,
        failing_read: bool = False,
    ) -> None:
        self.daily = {row.day: row for row in daily}
        self.monthly = dict(monthly or {})
        self.failing_read = failing_read
        self.steps: list[str] = []

    def _sorted(self, first: date, last: date) -> list[StoredKzDailyCount]:
        return [self.daily[day] for day in sorted(self.daily) if first <= day <= last]

    async def list_daily_days(self, first: date, last: date) -> Collection[date]:
        return {row.day for row in self._sorted(first, last)}

    async def sum_counter(self, day: date, name: str, screen: str) -> int | None:
        raise NotImplementedError

    async def upsert_daily(self, count: KzDailyCount, computed_at: datetime) -> None:
        raise NotImplementedError

    async def list_daily(self, first: date, last: date) -> Sequence[KzDailyCount]:
        self.steps.append("read")
        if self.failing_read:
            raise RuntimeError("database gone")
        return [
            KzDailyCount(row.day, row.count, row.guest_estimate, row.method_version)
            for row in self._sorted(first, last)
        ]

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
        raise NotImplementedError

    async def lock_alerts(self) -> None:
        raise NotImplementedError

    async def get_last_alerted_at(self, kind: str) -> datetime | None:
        raise NotImplementedError

    async def add_alert(self, kind: str, measured_value: Decimal, alerted_at: datetime) -> None:
        raise NotImplementedError

    async def list_daily_page(
        self, first: date, last: date, *, newest_first: bool, offset: int, limit: int
    ) -> Sequence[StoredKzDailyCount]:
        rows = self._sorted(first, last)
        if newest_first:
            rows.reverse()
        return rows[offset : offset + limit]

    async def count_daily(self, first: date, last: date) -> int:
        return len(self._sorted(first, last))

    async def get_latest_daily(self) -> StoredKzDailyCount | None:
        return self.daily[max(self.daily)] if self.daily else None

    async def list_monthly_unique_users(self, first_month: str, last_month: str) -> Sequence[int]:
        return [self.monthly[m] for m in sorted(self.monthly) if first_month <= m <= last_month]


def stored(day: date, count: int, guest_estimate: int | None = None) -> StoredKzDailyCount:
    return StoredKzDailyCount(
        day=day,
        count=count,
        guest_estimate=guest_estimate,
        method_version=METHOD,
        computed_at=COMPUTED_AT,
    )
