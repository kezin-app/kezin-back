"""Working-day calendar port. Owner: app_configs. Consumers: users, reports, incidents.

Until the app_configs epic, users binds it to an interim Monday-Friday adapter.
"""

from datetime import date, datetime
from typing import Protocol


class WorkingDayCalendarReader(Protocol):
    async def add_working_days(
        self, start: datetime, days: int
    ) -> datetime: ...  # KZ official calendar, Asia/Almaty

    async def is_working_day(self, day: date) -> bool: ...
