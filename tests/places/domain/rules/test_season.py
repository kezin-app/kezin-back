from datetime import date, datetime

from app.modules.places.domain.entities import SeasonWindow
from app.modules.places.domain.rules.season import covered_dates, is_in_season, season_window


def test_a_window_with_a_missing_bound_is_no_data() -> None:
    assert season_window("05-01", None) is None
    assert season_window(None, "10-31") is None
    assert season_window("05-01", "10-31") == SeasonWindow("05-01", "10-31")


def test_the_end_of_the_window_is_inclusive() -> None:
    window = SeasonWindow("05-01", "10-31")

    assert is_in_season(date(2026, 5, 1), window)
    assert is_in_season(date(2026, 10, 31), window)
    assert not is_in_season(date(2026, 11, 1), window)
    assert not is_in_season(date(2026, 4, 30), window)


def test_a_window_may_cross_the_year_end() -> None:
    window = SeasonWindow("11-01", "03-31")

    assert is_in_season(date(2026, 12, 31), window)
    assert is_in_season(date(2027, 1, 1), window)
    assert is_in_season(date(2027, 3, 31), window)
    assert not is_in_season(date(2027, 4, 1), window)
    assert not is_in_season(date(2026, 10, 31), window)


def test_leap_day_belongs_to_a_window_that_contains_it() -> None:
    assert is_in_season(date(2028, 2, 29), SeasonWindow("02-01", "03-01"))


def test_covered_dates_end_exclusive_at_midnight() -> None:
    assert covered_dates(datetime(2026, 12, 1, 22, 0), datetime(2026, 12, 2, 0, 0)) == [
        date(2026, 12, 1)
    ]
    assert covered_dates(datetime(2026, 12, 1, 22, 0), datetime(2026, 12, 2, 1, 0)) == [
        date(2026, 12, 1),
        date(2026, 12, 2),
    ]
