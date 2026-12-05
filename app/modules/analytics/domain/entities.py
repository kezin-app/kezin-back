from dataclasses import dataclass
from datetime import date
from uuid import UUID

from app.modules.analytics.domain.enums import CounterName


@dataclass(frozen=True, slots=True)
class DailyCounterKey:
    """The dimensions of one `analytics_daily_counters` row (analytics.md §2.1). Nothing in it
    identifies a person: a day, a counter name and the event's category and type."""

    day: date
    name: CounterName
    platform: str | None = None
    app_version: str | None = None
    screen: str | None = None
    category_id: UUID | None = None
    event_type: str | None = None
