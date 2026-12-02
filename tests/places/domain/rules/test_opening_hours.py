from datetime import date, datetime, time

from app.modules.places.domain.entities import HoursException, Interval
from app.modules.places.domain.rules.opening_hours import (
    day_hours,
    is_fully_open,
    parse_exception,
    parse_time,
    parse_weekly_hours,
)

MONDAY = date(2026, 12, 7)
TUESDAY = date(2026, 12, 8)


_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _hours(day_intervals: dict[str, list[dict[str, str]]]):
    weekly = parse_weekly_hours(day_intervals)
    assert weekly is not None
    return weekly


def test_a_null_or_empty_hours_object_is_no_data() -> None:
    assert parse_weekly_hours(None) is None
    assert parse_weekly_hours({}) is None


def test_24_00_is_read_as_midnight() -> None:
    assert parse_time("24:00") == time(0, 0)
    assert parse_time("09:30") == time(9, 30)


def test_a_missing_weekday_is_closed() -> None:
    weekly = _hours({"monday": [{"opens": "10:00", "closes": "20:00"}]})

    assert day_hours(TUESDAY, weekly, {}).is_closed


def test_a_plain_day_lists_its_intervals_in_order() -> None:
    weekly = _hours(
        {"monday": [{"opens": "16:00", "closes": "22:00"}, {"opens": "09:00", "closes": "13:00"}]}
    )

    hours = day_hours(MONDAY, weekly, {})

    assert hours.intervals == (
        Interval(time(9, 0), time(13, 0)),
        Interval(time(16, 0), time(22, 0)),
    )
    assert not hours.is_closed
    assert not hours.is_exception


def test_an_after_midnight_tail_shows_on_the_next_date() -> None:
    weekly = _hours({"monday": [{"opens": "20:00", "closes": "02:00"}]})

    assert day_hours(TUESDAY, weekly, {}).intervals == (Interval(time(0, 0), time(2, 0)),)
    assert day_hours(MONDAY, weekly, {}).intervals == (Interval(time(20, 0), time(2, 0)),)


def test_an_exception_replaces_the_date_and_cuts_the_tail() -> None:
    weekly = _hours({"monday": [{"opens": "20:00", "closes": "02:00"}]})
    exceptions = {TUESDAY: parse_exception(TUESDAY, True, [], {"ru": "Выходной"})}

    tuesday = day_hours(TUESDAY, weekly, exceptions)

    assert tuesday.is_closed
    assert tuesday.is_exception
    assert tuesday.note == {"ru": "Выходной"}
    assert not is_fully_open(
        datetime(2026, 12, 8, 0, 30), datetime(2026, 12, 8, 1, 30), weekly, exceptions
    )
    assert is_fully_open(
        datetime(2026, 12, 7, 21, 0), datetime(2026, 12, 7, 23, 0), weekly, exceptions
    )


def test_an_exception_with_intervals_opens_a_closed_weekday() -> None:
    weekly = _hours({"tuesday": []})
    exception = HoursException(TUESDAY, False, (Interval(time(12, 0), time(14, 0)),), None)

    hours = day_hours(TUESDAY, weekly, {TUESDAY: exception})

    assert hours.intervals == exception.intervals
    assert not hours.is_closed


def test_an_interval_must_fit_inside_one_open_span() -> None:
    weekly = _hours({"monday": [{"opens": "10:00", "closes": "22:00"}]})

    assert is_fully_open(datetime(2026, 12, 7, 10, 0), datetime(2026, 12, 7, 22, 0), weekly, {})
    assert not is_fully_open(datetime(2026, 12, 7, 9, 59), datetime(2026, 12, 7, 12, 0), weekly, {})
    assert not is_fully_open(datetime(2026, 12, 7, 21, 0), datetime(2026, 12, 7, 22, 1), weekly, {})


def test_back_to_back_days_join_across_midnight() -> None:
    weekly = _hours(
        {
            "monday": [{"opens": "10:00", "closes": "24:00"}],
            "tuesday": [{"opens": "00:00", "closes": "08:00"}],
        }
    )

    assert is_fully_open(datetime(2026, 12, 7, 23, 0), datetime(2026, 12, 8, 1, 0), weekly, {})


def test_equal_opens_and_closes_is_a_24_hour_day() -> None:
    weekly = _hours({day: [{"opens": "00:00", "closes": "00:00"}] for day in _DAYS})

    assert is_fully_open(datetime(2026, 12, 7, 3, 0), datetime(2026, 12, 9, 3, 0), weekly, {})


def test_a_week_from_year_end_uses_the_weekday_of_each_date() -> None:
    weekly = _hours({"thursday": [{"opens": "10:00", "closes": "18:00"}]})

    assert is_fully_open(datetime(2026, 12, 31, 11, 0), datetime(2026, 12, 31, 12, 0), weekly, {})
    assert not is_fully_open(datetime(2027, 1, 1, 11, 0), datetime(2027, 1, 1, 12, 0), weekly, {})
