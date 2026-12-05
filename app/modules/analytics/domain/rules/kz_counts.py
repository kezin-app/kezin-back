"""Rules of the regulator counter of users from Kazakhstan (analytics.md §2.5 to §2.7, §7;
BRQ-13 S4 steps 1-2, A13, AC10; BRQ-13 R9 with BRQ-14 R10; Q-ANALYTICS-4; D-26).

Counts and averages only: nothing here takes or returns a user identifier.
"""

from collections.abc import Collection, Sequence
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Final
from zoneinfo import ZoneInfo

from app.modules.analytics.domain.exceptions import AnalyticsRangeInvalidError

ANALYTICS_TIME_ZONE: Final = ZoneInfo("Asia/Almaty")
# Days before yesterday that a run fills when they have no row (auth keeps 35 days).
CATCH_UP_DAYS: Final = 7
# The guest estimate: the guest feed's daily `screen_view` count divided by a fixed number of
# views per session, labelled as an estimate (Q-ANALYTICS-4; Q-E22-1 default).
GUEST_SCREEN: Final = "guest_feed"
GUEST_SCREEN_COUNTER: Final = "screen_view"
VIEWS_PER_SESSION: Final = 3
# Early warning before the 100 000 legal-representative duty (BRQ-13 A13; D-26).
ALERT_THRESHOLD: Final = 80_000
ROLLING_AVERAGE_ROWS: Final = 30
ALERT_INTERVAL: Final = timedelta(days=30)
# The regulator dashboard: averages over the last 6 complete months (Q-ANALYTICS-6), lists and
# exports over at most 400 days (analytics.md §8), the only list sort key.
SUMMARY_MONTHS: Final = 6
MAX_RANGE_DAYS: Final = 400
DAILY_COUNT_SORT_KEY: Final = "day"

_CENTS: Final = Decimal("0.01")
_WHOLE: Final = Decimal("1")


def analytics_day(at: datetime) -> date:
    """The Asia/Almaty calendar date of the aware instant `at`."""
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("the run time must be timezone-aware")
    return at.astimezone(ANALYTICS_TIME_ZONE).date()


def days_to_count(today: date, stored_days: Collection[date]) -> list[date]:
    """Yesterday, always (it is recounted), and every day of the `CATCH_UP_DAYS` before it that
    has no row yet, oldest first."""
    yesterday = today - timedelta(days=1)
    missing = [
        yesterday - timedelta(days=offset)
        for offset in range(CATCH_UP_DAYS, 0, -1)
        if yesterday - timedelta(days=offset) not in stored_days
    ]
    return [*missing, yesterday]


def catch_up_range(today: date) -> tuple[date, date]:
    """First and last day a run may fill besides yesterday."""
    yesterday = today - timedelta(days=1)
    return yesterday - timedelta(days=CATCH_UP_DAYS), yesterday - timedelta(days=1)


def guest_estimate(guest_feed_views: int | None) -> int | None:
    """Estimated guests of a day; `None` when the day has no guest feed view counter."""
    if guest_feed_views is None:
        return None
    return int(
        (Decimal(guest_feed_views) / VIEWS_PER_SESSION).quantize(_WHOLE, rounding=ROUND_HALF_UP)
    )


def previous_month(today: date) -> str | None:
    """The month that just ended as `YYYY-MM`, while it may still change: on the 1st and on the
    `CATCH_UP_DAYS` after it, when a run may still fill its last days. Later `None`."""
    if today.day > CATCH_UP_DAYS + 1:
        return None
    return (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def is_month_write_due(
    today: date, month: str, counted_days: Collection[date], has_row: bool
) -> bool:
    """Always on the 1st; on the days after it, when the month has no row yet or this run
    counted one of its days, so a day filled late corrects the month's mean."""
    if today.day == 1 or not has_row:
        return True
    return any(day.strftime("%Y-%m") == month for day in counted_days)


def month_bounds(month: str) -> tuple[date, date]:
    """First and last day of a `YYYY-MM` month."""
    first = date.fromisoformat(f"{month}-01")
    following = (first + timedelta(days=31)).replace(day=1)
    return first, following - timedelta(days=1)


def average_count(counts: Sequence[int]) -> Decimal | None:
    """Mean of daily counts to two decimals (`numeric(12,2)`); `None` without counts."""
    if not counts:
        return None
    return (Decimal(sum(counts)) / len(counts)).quantize(_CENTS, rounding=ROUND_HALF_UP)


def rounded_count(value: Decimal) -> int:
    return int(value.quantize(_WHOLE, rounding=ROUND_HALF_UP))


def is_alert_due(average: Decimal | None, last_alerted_at: datetime | None, now: datetime) -> bool:
    """The rolling average is above the threshold and no alert was sent in the last 30 days."""
    if average is None or average <= ALERT_THRESHOLD:
        return False
    return last_alerted_at is None or now - last_alerted_at >= ALERT_INTERVAL


def is_threshold_exceeded(average: Decimal | None) -> bool:
    """The rolling average is above the early-warning threshold (the alert rule's comparison)."""
    return average is not None and average > ALERT_THRESHOLD


def last_complete_month(today: date) -> str:
    """The calendar month before the one of `today`, as `YYYY-MM`."""
    return (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def shift_month(month: str, months: int) -> str:
    """The `YYYY-MM` month `months` months after `month` (before it when negative)."""
    year, number = (int(part) for part in month.split("-"))
    index = year * 12 + number - 1 + months
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def check_range(first: date, last: date) -> None:
    """`to` before `from`, or more than `MAX_RANGE_DAYS` after it, is `ANALYTICS_RANGE_INVALID`."""
    if last < first or (last - first).days > MAX_RANGE_DAYS:
        raise AnalyticsRangeInvalidError(first, last)
