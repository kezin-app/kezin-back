import asyncio
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.modules.app_configs.public.working_day_calendar_reader import (
    AppConfigsWorkingDayCalendarReader,
)

ALMATY = ZoneInfo("Asia/Almaty")


class CalendarFake:
    def __init__(self, overrides: Mapping[date, bool]) -> None:
        self._overrides = overrides
        self.windows: list[tuple[date, date]] = []

    async def list_overrides(self, first: date, last: date) -> Mapping[date, bool]:
        self.windows.append((first, last))
        return {day: value for day, value in self._overrides.items() if first <= day <= last}

    async def get_override(self, day: date) -> bool | None:
        return self._overrides.get(day)


def test_a_holiday_moves_the_due_date_with_one_query() -> None:
    calendar = CalendarFake({date(2026, 12, 16): False})
    reader = AppConfigsWorkingDayCalendarReader(calendar)
    start = datetime(2026, 12, 15, 9, 0, tzinfo=ALMATY)

    result = asyncio.run(reader.add_working_days(start, 1))

    assert result == datetime(2026, 12, 17, 9, 0, tzinfo=ALMATY)
    assert len(calendar.windows) == 1


def test_a_long_closure_widens_the_window() -> None:
    closed = {date(2026, 12, 1) + timedelta(days=offset): False for offset in range(0, 60)}
    calendar = CalendarFake(closed)
    reader = AppConfigsWorkingDayCalendarReader(calendar)

    result = asyncio.run(reader.add_working_days(datetime(2026, 11, 30, 9, 0, tzinfo=ALMATY), 1))

    assert result.date() == date(2027, 2, 1)
    assert len(calendar.windows) > 1


def test_is_working_day_uses_the_override_then_the_weekday() -> None:
    reader = AppConfigsWorkingDayCalendarReader(
        CalendarFake({date(2026, 12, 16): False, date(2026, 12, 19): True})
    )

    assert asyncio.run(reader.is_working_day(date(2026, 12, 16))) is False
    assert asyncio.run(reader.is_working_day(date(2026, 12, 19))) is True
    assert asyncio.run(reader.is_working_day(date(2026, 12, 20))) is False
    assert asyncio.run(reader.is_working_day(date(2026, 12, 21))) is True
