"""`WorkingDayCalendarReader` over `app_working_calendar` (`_ports.md`; BRQ-13 R2, AC2; BRQ-02 R7).

One query loads the override rows of a window after the start; the walk is the pure rule in
`domain/rules/working_days.py`. A walk that runs past the window loads a larger one.
"""

from datetime import date, datetime, timedelta

from app.modules.app_configs.domain.interfaces.repositories import WorkingCalendarRepository
from app.modules.app_configs.domain.rules.working_days import (
    ALMATY,
    add_working_days,
    is_working_day,
    lookup_window_days,
)


class AppConfigsWorkingDayCalendarReader:
    def __init__(self, calendar: WorkingCalendarRepository) -> None:
        self._calendar = calendar

    async def add_working_days(self, start: datetime, days: int) -> datetime:
        if days < 0:
            raise ValueError("days must not be negative")
        first = start.astimezone(ALMATY).date()
        window = lookup_window_days(days)
        while True:
            covered_until = first + timedelta(days=window)
            overrides = await self._calendar.list_overrides(first, covered_until)
            result = add_working_days(start, days, overrides, covered_until)
            if result is not None:
                return result
            window *= 2

    async def is_working_day(self, day: date) -> bool:
        override = await self._calendar.get_override(day)
        return is_working_day(day, {} if override is None else {day: override})
