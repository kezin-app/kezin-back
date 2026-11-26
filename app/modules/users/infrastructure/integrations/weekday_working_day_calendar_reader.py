"""INTERIM (epic 3): stands in for app_configs `WorkingDayCalendarReader` until the app_configs
epic.

Monday to Friday in Asia/Almaty are working days; public holidays are ignored, so a due date is
never later than the legal one (D-E3-4).
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

_ALMATY = ZoneInfo("Asia/Almaty")
_SATURDAY = 5


class WeekdayWorkingDayCalendarReader:
    """INTERIM (epic 3): stands in for app_configs `WorkingDayCalendarReader` until the
    app_configs epic. Keeps the Asia/Almaty time of day and refuses negative days."""

    async def add_working_days(self, start: datetime, days: int) -> datetime:
        if days < 0:
            raise ValueError("days must not be negative")
        current = start.astimezone(_ALMATY)
        remaining = days
        while remaining > 0:
            current += timedelta(days=1)
            if _is_weekday(current.date()):
                remaining -= 1
        return current

    async def is_working_day(self, day: date) -> bool:
        return _is_weekday(day)


def _is_weekday(day: date) -> bool:
    return day.weekday() < _SATURDAY
