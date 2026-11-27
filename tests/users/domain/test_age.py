from datetime import UTC, date, datetime

import pytest

from app.modules.users.domain.rules.age import age_in_years, almaty_date, is_of_minimum_age


def test_the_almaty_date_is_ahead_of_utc_late_in_the_evening() -> None:
    assert almaty_date(datetime(2026, 11, 26, 20, 0, tzinfo=UTC)) == date(2026, 11, 27)
    assert almaty_date(datetime(2026, 11, 26, 18, 59, tzinfo=UTC)) == date(2026, 11, 26)


@pytest.mark.parametrize(
    ("date_of_birth", "on", "years"),
    [
        (date(2008, 11, 27), date(2026, 11, 27), 18),
        (date(2008, 11, 28), date(2026, 11, 27), 17),
        (date(2008, 12, 31), date(2026, 1, 1), 17),
        (date(2008, 2, 29), date(2026, 2, 28), 17),
        (date(2008, 2, 29), date(2026, 3, 1), 18),
        (date(2030, 1, 1), date(2026, 11, 27), -4),
    ],
)
def test_age_counts_whole_years(date_of_birth: date, on: date, years: int) -> None:
    assert age_in_years(date_of_birth, on) == years


def test_someone_whose_18th_birthday_is_today_in_almaty_is_of_age() -> None:
    at = datetime(2026, 11, 26, 19, 30, tzinfo=UTC)

    assert is_of_minimum_age(date(2008, 11, 27), at)


def test_one_day_short_of_18_in_almaty_is_under_age() -> None:
    at = datetime(2026, 11, 26, 18, 30, tzinfo=UTC)

    assert not is_of_minimum_age(date(2008, 11, 27), at)
