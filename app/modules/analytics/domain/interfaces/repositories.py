from collections.abc import Collection, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from app.modules.analytics.domain.entities import (
    CounterFilter,
    DailyCounter,
    DailyCounterKey,
    DailyCounterSum,
    EventMetric,
    EventMetricFilter,
    FunnelFilter,
    KzDailyCount,
    MetricsOrder,
    MetricsPeriod,
    MetricsWindow,
    StoredKzDailyCount,
    WeekEventCounts,
    WeeklyMetric,
)
from app.modules.analytics.domain.enums import CounterName


class EventMetricRepository(Protocol):
    """`analytics_event_metrics`: one row per evaluated, non-cancelled event (analytics.md §2.2)."""

    async def lock_event(self, event_id: UUID) -> None:
        """Take the transaction lock of one event's metrics row, held until commit or rollback.
        Lock order: the event first, then its week(s) (story 22-4 Design Notes)."""
        ...

    async def get(self, event_id: UUID) -> EventMetric | None: ...

    async def save(self, metric: EventMetric) -> None:
        """Insert the row or overwrite every column of the existing one."""
        ...

    async def delete(self, event_id: UUID) -> EventMetric | None:
        """Delete the row; returns what was deleted, `None` when there was no row."""
        ...

    async def list_week_counts(self, week_start: date) -> Sequence[WeekEventCounts]:
        """The counts of every event of one week, whatever its recording status."""
        ...

    async def list_metrics(
        self, filters: EventMetricFilter, order: MetricsOrder, window: MetricsWindow
    ) -> tuple[list[EventMetric], int]:
        """The rows whose `start_at` falls on a day of the period (Asia/Almaty) and that match
        every given filter, in `order` (nulls last, then `event_id`), cut to `window`; and the
        number of matching rows. `order.sort_key` is one of `EVENT_SORT_KEYS`."""
        ...


class WeeklyMetricRepository(Protocol):
    """`analytics_weekly_metrics`: Weekly Attended Participations per Monday (analytics.md §2.3)."""

    async def lock_week(self, week_start: date) -> None:
        """Take the transaction lock of one week, held until commit or rollback, so two events of
        the same week never recompute it from stale rows."""
        ...

    async def get(self, week_start: date) -> int | None:
        """The stored Weekly Attended Participations, `None` when the week has no row."""
        ...

    async def save(
        self, week_start: date, weekly_attended_participations: int, now: datetime
    ) -> None:
        """Insert the week or overwrite its value and `updated_at`."""
        ...

    async def list_weeks(
        self, period: MetricsPeriod, order: MetricsOrder, window: MetricsWindow
    ) -> tuple[list[WeeklyMetric], int]:
        """The weeks whose Monday falls in the period, in `order` (`week_start`), cut to
        `window`; and the number of such weeks."""
        ...


class DailyCounterRepository(Protocol):
    """`analytics_daily_counters`: per-day sums only (analytics.md §2.1)."""

    async def add(self, key: DailyCounterKey, amount: int, *, now: datetime) -> None:
        """Insert the row of `key` with `amount` or add `amount` to it (one upsert)."""
        ...

    async def subtract_if_possible(
        self, key: DailyCounterKey, amount: int, *, now: datetime
    ) -> bool:
        """Subtract `amount` from the row of `key` when its count is at least `amount`. False
        (nothing changed) when the row is missing or the count would fall below zero."""
        ...

    async def sum_by_day(
        self, filters: FunnelFilter, names: Collection[CounterName]
    ) -> Sequence[DailyCounterSum]:
        """The sum of each of `names` per day over the rows of the period that match every given
        filter (an equality, so a platform filter never matches a row without a platform); one
        item per (day, name) that has at least one row."""
        ...

    async def list_counters(
        self, filters: CounterFilter, order: MetricsOrder, window: MetricsWindow
    ) -> tuple[list[DailyCounter], int]:
        """The rows of the period that match every given filter, in `order` (`day` or `count`),
        then by name and row, cut to `window`; and the number of matching rows."""
        ...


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

    async def list_daily_page(
        self, first: date, last: date, *, newest_first: bool, offset: int, limit: int
    ) -> Sequence[StoredKzDailyCount]:
        """One page of the rows between `first` and `last` inclusive, ordered by day."""
        ...

    async def count_daily(self, first: date, last: date) -> int:
        """Number of rows between `first` and `last` inclusive."""
        ...

    async def get_latest_daily(self) -> StoredKzDailyCount | None:
        """The row of the newest day, `None` without rows."""
        ...

    async def list_monthly_unique_users(self, first_month: str, last_month: str) -> Sequence[int]:
        """`unique_users` of the monthly rows from `first_month` to `last_month` (`YYYY-MM`,
        inclusive), oldest first; months without a row are absent."""
        ...


class MetricsStateRepository(Protocol):
    """`analytics_metrics_state`: the single row of the last reconciliation (analytics.md §2.4)."""

    async def set_last_recalculated_at(self, at: datetime) -> None: ...

    async def get_last_recalculated_at(self) -> datetime | None:
        """`None` when the metrics were never reconciled (no row, or a null value)."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
