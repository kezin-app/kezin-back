from datetime import UTC, date, datetime

from app.modules.audits.domain.rules.retention import purge_after


def test_purge_after_is_the_almaty_day_plus_twelve_months() -> None:
    assert purge_after(datetime(2026, 11, 30, 10, 0, tzinfo=UTC)) == date(2027, 11, 30)


def test_the_almaty_day_decides_near_midnight() -> None:
    assert purge_after(datetime(2026, 12, 31, 20, 0, tzinfo=UTC)) == date(2028, 1, 1)
    assert purge_after(datetime(2026, 12, 31, 18, 59, tzinfo=UTC)) == date(2027, 12, 31)


def test_the_leap_day_becomes_the_28th() -> None:
    assert purge_after(datetime(2028, 2, 29, 6, 0, tzinfo=UTC)) == date(2029, 2, 28)
