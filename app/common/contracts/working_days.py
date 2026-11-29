"""Working-day calendar port. Owner: app_configs. Consumers: users, reports, incidents.

Bound to the app_configs reader over `app_working_calendar`: Monday to Friday are working days
in Asia/Almaty unless a calendar row says otherwise.
"""

from datetime import date, datetime
from typing import Protocol


class WorkingDayCalendarReader(Protocol):
    async def add_working_days(
        self, start: datetime, days: int
    ) -> datetime: ...  # KZ official calendar, Asia/Almaty

    async def is_working_day(self, day: date) -> bool: ...
