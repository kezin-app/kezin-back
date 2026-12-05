from datetime import UTC, date, datetime

from app.modules.places.domain.rules.checked_at import (
    is_not_checked_90_days,
    local_today,
    stale_before,
)

TODAY = date(2026, 12, 1)


def test_a_place_never_checked_is_not_checked() -> None:
    assert is_not_checked_90_days(None, TODAY)


def test_the_ninetieth_day_is_still_checked_and_the_ninety_first_is_not() -> None:
    assert stale_before(TODAY) == date(2026, 9, 2)
    assert not is_not_checked_90_days(date(2026, 9, 2), TODAY)
    assert is_not_checked_90_days(date(2026, 9, 1), TODAY)


def test_today_is_the_local_date_in_almaty() -> None:
    assert local_today(datetime(2026, 11, 30, 20, 0, tzinfo=UTC)) == date(2026, 12, 1)
