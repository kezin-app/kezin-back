import asyncio
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.modules.users.infrastructure.integrations.weekday_working_day_calendar_reader import (
    WeekdayWorkingDayCalendarReader,
)

ALMATY = ZoneInfo("Asia/Almaty")
READER = WeekdayWorkingDayCalendarReader()


def test_one_working_day_after_a_friday_is_the_monday() -> None:
    friday = datetime(2026, 11, 27, 10, 30, tzinfo=ALMATY)

    assert asyncio.run(READER.add_working_days(friday, 1)) == datetime(
        2026, 11, 30, 10, 30, tzinfo=ALMATY
    )


def test_fifteen_working_days_skip_three_weekends() -> None:
    thursday = datetime(2026, 11, 26, 9, 0, tzinfo=ALMATY)

    assert asyncio.run(READER.add_working_days(thursday, 15)).date() == date(2026, 12, 17)


def test_days_are_counted_in_asia_almaty_for_a_utc_start() -> None:
    sunday_utc_is_monday_in_almaty = datetime(2026, 11, 29, 19, 30, tzinfo=UTC)

    result = asyncio.run(READER.add_working_days(sunday_utc_is_monday_in_almaty, 1))

    assert result == datetime(2026, 12, 1, 0, 30, tzinfo=ALMATY)


def test_zero_days_keeps_the_start() -> None:
    start = datetime(2026, 11, 28, 12, 0, tzinfo=ALMATY)

    assert asyncio.run(READER.add_working_days(start, 0)) == start


def test_negative_days_are_refused() -> None:
    with pytest.raises(ValueError):
        asyncio.run(READER.add_working_days(datetime(2026, 11, 27, tzinfo=ALMATY), -1))


@pytest.mark.parametrize(
    ("day", "is_working"),
    [(date(2026, 11, 27), True), (date(2026, 11, 28), False), (date(2026, 11, 29), False)],
)
def test_monday_to_friday_are_working_days(day: date, is_working: bool) -> None:
    assert asyncio.run(READER.is_working_day(day)) is is_working
