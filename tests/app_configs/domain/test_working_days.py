from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.modules.app_configs.domain.rules.working_days import (
    add_working_days,
    is_working_day,
    lookup_window_days,
)

ALMATY = ZoneInfo("Asia/Almaty")
FAR = date(2030, 1, 1)


def test_monday_to_friday_work_and_weekends_do_not_by_default() -> None:
    assert is_working_day(date(2026, 11, 27), {}) is True
    assert is_working_day(date(2026, 11, 28), {}) is False
    assert is_working_day(date(2026, 11, 29), {}) is False


def test_an_override_wins_in_both_directions() -> None:
    overrides = {date(2026, 11, 27): False, date(2026, 11, 28): True}

    assert is_working_day(date(2026, 11, 27), overrides) is False
    assert is_working_day(date(2026, 11, 28), overrides) is True


def test_one_working_day_after_a_friday_is_the_monday_with_the_same_time() -> None:
    friday = datetime(2026, 11, 27, 10, 30, tzinfo=ALMATY)

    assert add_working_days(friday, 1, {}, FAR) == datetime(2026, 11, 30, 10, 30, tzinfo=ALMATY)


def test_a_holiday_is_skipped() -> None:
    friday = datetime(2026, 11, 27, 10, 30, tzinfo=ALMATY)

    result = add_working_days(friday, 1, {date(2026, 11, 30): False}, FAR)

    assert result == datetime(2026, 12, 1, 10, 30, tzinfo=ALMATY)


def test_a_transferred_working_saturday_counts() -> None:
    friday = datetime(2026, 11, 27, 10, 30, tzinfo=ALMATY)

    result = add_working_days(friday, 1, {date(2026, 11, 28): True}, FAR)

    assert result == datetime(2026, 11, 28, 10, 30, tzinfo=ALMATY)


def test_fifteen_working_days_skip_three_weekends() -> None:
    thursday = datetime(2026, 11, 26, 9, 0, tzinfo=ALMATY)

    assert add_working_days(thursday, 15, {}, FAR) is not None
    assert add_working_days(thursday, 15, {}, FAR).date() == date(2026, 12, 17)  # type: ignore[union-attr]


def test_days_are_counted_in_asia_almaty_for_a_utc_start() -> None:
    sunday_in_utc_is_monday_in_almaty = datetime(2026, 11, 29, 19, 30, tzinfo=UTC)

    result = add_working_days(sunday_in_utc_is_monday_in_almaty, 1, {}, FAR)

    assert result == datetime(2026, 12, 1, 0, 30, tzinfo=ALMATY)


def test_zero_days_returns_the_start_in_almaty() -> None:
    start = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)

    assert add_working_days(start, 0, {}, FAR) == start.astimezone(ALMATY)


def test_negative_days_are_refused() -> None:
    with pytest.raises(ValueError):
        add_working_days(datetime(2026, 11, 27, tzinfo=ALMATY), -1, {}, FAR)


def test_the_walk_asks_for_more_days_when_the_loaded_window_ends() -> None:
    start = datetime(2026, 11, 27, 10, 0, tzinfo=ALMATY)

    assert add_working_days(start, 5, {}, date(2026, 11, 30)) is None


def test_the_lookup_window_is_twice_the_days_plus_two_weeks() -> None:
    assert lookup_window_days(15) == 44
