from datetime import UTC, date, datetime

import pytest

from app.modules.attendances.domain.rules.reporting_week import reporting_week_bounds


def test_the_week_runs_monday_to_monday_in_almaty() -> None:
    start, end = reporting_week_bounds(date(2026, 11, 30))  # a Monday

    assert start.astimezone(UTC) == datetime(2026, 11, 29, 19, 0, tzinfo=UTC)
    assert end.astimezone(UTC) == datetime(2026, 12, 6, 19, 0, tzinfo=UTC)


@pytest.mark.parametrize("day", [date(2026, 12, 2), date(2026, 12, 6)])
def test_any_day_stands_for_its_own_week(day: date) -> None:
    assert reporting_week_bounds(day) == reporting_week_bounds(date(2026, 11, 30))
