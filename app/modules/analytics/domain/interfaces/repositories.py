from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from app.modules.analytics.domain.entities import (
    EventMetric,
    EventMetricFilter,
    MetricsOrder,
    MetricsPeriod,
    MetricsWindow,
    WeekEventCounts,
    WeeklyMetric,
)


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


class MetricsStateRepository(Protocol):
    """`analytics_metrics_state`: the single row of the last reconciliation (analytics.md §2.4)."""

    async def get_last_recalculated_at(self) -> datetime | None:
        """`None` when the metrics were never reconciled (no row, or a null value)."""
        ...
