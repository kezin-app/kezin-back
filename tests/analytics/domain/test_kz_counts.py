from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.modules.analytics.domain.exceptions import AnalyticsRangeInvalidError
from app.modules.analytics.domain.rules.kz_counts import (
    ALERT_THRESHOLD,
    MAX_RANGE_DAYS,
    analytics_day,
    average_count,
    catch_up_range,
    check_range,
    days_to_count,
    guest_estimate,
    is_alert_due,
    is_month_write_due,
    is_threshold_exceeded,
    last_complete_month,
    month_bounds,
    previous_month,
    rounded_count,
    shift_month,
)

NOW = datetime(2026, 12, 5, 12, tzinfo=UTC)


def test_the_run_day_is_the_almaty_date() -> None:
    # 19:15 UTC on the 4th is 00:15 on the 5th in Almaty.
    assert analytics_day(datetime(2026, 12, 4, 19, 15, tzinfo=UTC)) == date(2026, 12, 5)
    assert analytics_day(datetime(2026, 12, 4, 18, 59, tzinfo=UTC)) == date(2026, 12, 4)
    with pytest.raises(ValueError, match="timezone-aware"):
        analytics_day(datetime(2026, 12, 4, 19, 15))


def test_days_to_count_are_the_missing_days_of_the_week_before_then_yesterday() -> None:
    today = date(2026, 12, 10)
    first, last = catch_up_range(today)
    assert (first, last) == (date(2026, 12, 2), date(2026, 12, 8))
    stored = {first + timedelta(days=offset) for offset in range(7)} - {date(2026, 12, 4)}

    assert days_to_count(today, stored) == [date(2026, 12, 4), date(2026, 12, 9)]
    assert days_to_count(today, stored | {date(2026, 12, 4), date(2026, 12, 9)}) == [
        date(2026, 12, 9)
    ]
    assert days_to_count(today, set()) == [first + timedelta(days=n) for n in range(8)]


@pytest.mark.parametrize(
    ("views", "estimate"), [(None, None), (0, 0), (1, 0), (2, 1), (3, 1), (10, 3), (11, 4)]
)
def test_guest_estimate_is_views_divided_by_three_rounded_half_up(
    views: int | None, estimate: int | None
) -> None:
    assert guest_estimate(views) == estimate


def test_previous_month_while_its_last_days_may_still_be_filled() -> None:
    assert previous_month(date(2026, 12, 1)) == "2026-11"
    assert previous_month(date(2027, 1, 1)) == "2026-12"
    assert previous_month(date(2026, 12, 8)) == "2026-11"
    assert previous_month(date(2026, 12, 9)) is None


def test_the_month_is_written_on_the_first_and_again_when_a_late_day_or_the_row_is_missing() -> (
    None
):
    first, second = date(2026, 12, 1), date(2026, 12, 2)
    assert is_month_write_due(first, "2026-11", [], has_row=True)
    assert not is_month_write_due(second, "2026-11", [date(2026, 12, 1)], has_row=True)
    assert is_month_write_due(second, "2026-11", [date(2026, 11, 30)], has_row=True)
    assert is_month_write_due(second, "2026-11", [], has_row=False)


@pytest.mark.parametrize(
    ("month", "bounds"),
    [
        ("2026-11", (date(2026, 11, 1), date(2026, 11, 30))),
        ("2026-12", (date(2026, 12, 1), date(2026, 12, 31))),
        ("2028-02", (date(2028, 2, 1), date(2028, 2, 29))),
    ],
)
def test_month_bounds(month: str, bounds: tuple[date, date]) -> None:
    assert month_bounds(month) == bounds


def test_average_is_the_mean_to_two_decimals() -> None:
    assert average_count([]) is None
    assert average_count([1, 2]) == Decimal("1.50")
    assert average_count([1, 1, 2]) == Decimal("1.33")
    assert average_count([2, 2, 1]) == Decimal("1.67")
    assert rounded_count(Decimal("80000.50")) == 80001
    assert rounded_count(Decimal("80000.49")) == 80000


def test_the_alert_is_due_above_80000_once_per_30_days() -> None:
    above = Decimal(ALERT_THRESHOLD) + Decimal("0.01")
    assert not is_alert_due(None, None, NOW)
    assert not is_alert_due(Decimal(ALERT_THRESHOLD), None, NOW)
    assert is_alert_due(above, None, NOW)
    assert not is_alert_due(above, NOW - timedelta(days=29, hours=23), NOW)
    assert is_alert_due(above, NOW - timedelta(days=30), NOW)


def test_the_last_complete_month_is_the_month_before_today() -> None:
    assert last_complete_month(date(2026, 12, 5)) == "2026-11"
    assert last_complete_month(date(2026, 12, 1)) == "2026-11"
    assert last_complete_month(date(2027, 1, 31)) == "2026-12"


def test_months_shift_across_years() -> None:
    assert shift_month("2026-11", -5) == "2026-06"
    assert shift_month("2026-03", -5) == "2025-10"
    assert shift_month("2026-12", 1) == "2027-01"
    assert shift_month("2026-01", 0) == "2026-01"


def test_the_threshold_is_exceeded_only_above_80000() -> None:
    assert is_threshold_exceeded(None) is False
    assert is_threshold_exceeded(Decimal(ALERT_THRESHOLD)) is False
    assert is_threshold_exceeded(Decimal("80000.01")) is True


def test_a_range_is_up_to_400_days_with_the_end_not_before_the_start() -> None:
    check_range(date(2026, 1, 1), date(2026, 1, 1))
    check_range(date(2026, 1, 1), date(2026, 1, 1) + timedelta(days=MAX_RANGE_DAYS))
    with pytest.raises(AnalyticsRangeInvalidError):
        check_range(date(2026, 1, 2), date(2026, 1, 1))
    with pytest.raises(AnalyticsRangeInvalidError):
        check_range(date(2026, 1, 1), date(2026, 1, 1) + timedelta(days=MAX_RANGE_DAYS + 1))
