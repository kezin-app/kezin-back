from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from app.modules.analytics.domain.entities import DailyCounterKey, EventMetric, WeekEventCounts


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
