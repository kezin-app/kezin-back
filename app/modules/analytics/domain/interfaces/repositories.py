from collections.abc import Collection, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

from app.modules.analytics.domain.entities import KzDailyCount


class KzCountRepository(Protocol):
    """`analytics_kz_daily_counts`, `analytics_kz_monthly_counts`, `analytics_threshold_alerts`,
    and the guest feed counter read from `analytics_daily_counters` (analytics.md §2.1, §2.5 to
    §2.7)."""

    async def list_daily_days(self, first: date, last: date) -> Collection[date]: ...

    async def sum_counter(self, day: date, name: str, screen: str) -> int | None:
        """Sum of a day's counter over every other dimension; `None` when no row matches."""
        ...

    async def upsert_daily(self, count: KzDailyCount, computed_at: datetime) -> None: ...

    async def list_daily(self, first: date, last: date) -> Sequence[KzDailyCount]:
        """Rows between `first` and `last` inclusive, oldest first."""
        ...

    async def list_latest_daily_counts(self, limit: int) -> Sequence[int]:
        """`count` of the newest `limit` rows by day."""
        ...

    async def has_monthly(self, month: str) -> bool: ...

    async def upsert_monthly(
        self,
        month: str,
        unique_users: int,
        average_daily: Decimal,
        method_version: str,
        computed_at: datetime,
    ) -> None: ...

    async def lock_alerts(self) -> None:
        """Serialises alert checks until the transaction ends."""
        ...

    async def get_last_alerted_at(self, kind: str) -> datetime | None: ...

    async def add_alert(self, kind: str, measured_value: Decimal, alerted_at: datetime) -> None: ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
