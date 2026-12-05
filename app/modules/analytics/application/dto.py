from dataclasses import dataclass


@dataclass(frozen=True)
class KzCountsRun:
    """Outcome of one `analytics.count_kz_users` run: numbers only."""

    days_counted: int
    days_failed: int
    month_written: str | None
    alerted: bool
