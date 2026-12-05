from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.modules.analytics.domain.enums import CounterName, CounterPlatform, EventType


@dataclass(frozen=True)
class CounterOccurrence:
    """One item of an ingest batch: occurrences of a name in one UTC hour (BRQ-14 S4 step 2).

    The hour only selects the Asia/Almaty day and is never stored (S4 step 3).
    """

    name: CounterName
    hour: datetime
    screen: str | None
    category_id: UUID | None
    event_type: EventType | None
    count: int


@dataclass(frozen=True)
class CounterKey:
    """The dimensions of one `analytics_daily_counters` row (analytics.md §2.1); no identifier."""

    day: date
    name: CounterName
    platform: CounterPlatform | None
    app_version: str | None
    screen: str | None
    category_id: UUID | None
    event_type: EventType | None

    def sort_key(self) -> tuple[str, ...]:
        """A total order over keys with nullable dimensions, so concurrent writers lock the
        counter rows in the same order (no deadlock)."""
        return (
            self.day.isoformat(),
            self.name.value,
            self.platform.value if self.platform else "",
            self.app_version or "",
            self.screen or "",
            str(self.category_id) if self.category_id else "",
            self.event_type.value if self.event_type else "",
        )


@dataclass(frozen=True)
class CounterIncrement:
    key: CounterKey
    count: int
