from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class KzDailyCount:
    """One row of `analytics_kz_daily_counts`: a day and numbers, no identifier."""

    day: date
    count: int
    guest_estimate: int | None
    method_version: str
