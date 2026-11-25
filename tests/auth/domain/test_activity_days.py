from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.modules.auth.domain.rules.activity_days import (
    ACTIVE_USER_COUNT_METHOD_VERSION,
    ACTIVITY_TIME_ZONE,
    activity_day,
    is_kz_phone,
    month_days,
    oldest_kept_activity_day,
)

ALMATY = timezone(timedelta(hours=5))


@pytest.mark.parametrize(
    ("at", "day"),
    [
        (datetime(2026, 11, 25, 23, 59, tzinfo=ALMATY), date(2026, 11, 25)),
        (datetime(2026, 11, 26, 0, 1, tzinfo=ALMATY), date(2026, 11, 26)),
        (datetime(2026, 11, 25, 18, 59, 59, tzinfo=UTC), date(2026, 11, 25)),
        (datetime(2026, 11, 25, 19, 0, tzinfo=UTC), date(2026, 11, 26)),
        (datetime(2026, 12, 31, 19, 0, tzinfo=UTC), date(2027, 1, 1)),
    ],
)
def test_activity_day_is_the_almaty_calendar_date(at: datetime, day: date) -> None:
    assert activity_day(at) == day


def test_activity_day_refuses_a_naive_time() -> None:
    with pytest.raises(ValueError):
        activity_day(datetime(2026, 11, 25, 12, 0))


@pytest.mark.parametrize(
    ("phone", "expected"),
    [
        ("+77011234567", True),
        ("+77771234567", True),
        ("+76001234567", False),
        ("+491512345678", False),
        ("77011234567", False),
        ("", False),
        (None, False),
    ],
)
def test_is_kz_phone_needs_the_plus_seven_seven_prefix(phone: str | None, expected: bool) -> None:
    assert is_kz_phone(phone) is expected


def test_rows_older_than_thirty_five_days_are_purged() -> None:
    today = date(2026, 11, 25)
    oldest_kept = oldest_kept_activity_day(today)

    assert oldest_kept == today - timedelta(days=35)
    assert today - timedelta(days=36) < oldest_kept
    assert today - timedelta(days=34) >= oldest_kept


@pytest.mark.parametrize(
    ("month", "first", "last"),
    [
        ("2026-11", date(2026, 11, 1), date(2026, 11, 30)),
        ("2026-12", date(2026, 12, 1), date(2026, 12, 31)),
        ("2028-02", date(2028, 2, 1), date(2028, 2, 29)),
        ("2027-02", date(2027, 2, 1), date(2027, 2, 28)),
        ("9999-12", date(9999, 12, 1), date(9999, 12, 31)),
    ],
)
def test_month_days_are_the_first_and_last_day(month: str, first: date, last: date) -> None:
    assert month_days(month) == (first, last)


@pytest.mark.parametrize(
    "month", ["0000-01", "2026-13", "2026-00", "2026-1", "26-11", "2026-11-01", ""]
)
def test_month_days_refuse_anything_but_yyyy_mm(month: str) -> None:
    with pytest.raises(ValueError):
        month_days(month)


def test_method_version_is_set() -> None:
    assert ACTIVE_USER_COUNT_METHOD_VERSION == "auth-activity-v1"


@pytest.mark.parametrize("at", [datetime(2026, 1, 15, 12, 0), datetime(2026, 7, 15, 12, 0)])
def test_the_installed_zone_data_puts_almaty_at_utc_plus_five(at: datetime) -> None:
    assert ZoneInfo("Asia/Almaty").utcoffset(at) == timedelta(hours=5)
    assert ACTIVITY_TIME_ZONE.utcoffset(at) == timedelta(hours=5)
