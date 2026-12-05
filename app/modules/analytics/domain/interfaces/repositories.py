from datetime import datetime
from typing import Protocol

from app.modules.analytics.domain.entities import DailyCounterKey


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
