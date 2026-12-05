from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from app.modules.analytics.domain.entities import CounterIncrement


class CounterRepository(Protocol):
    """`analytics_daily_counters` (analytics.md §2.1)."""

    async def add_counts(
        self, increments: Sequence[CounterIncrement], *, updated_at: datetime
    ) -> None:
        """Add each increment to its row, creating the row when missing, in the given order."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
