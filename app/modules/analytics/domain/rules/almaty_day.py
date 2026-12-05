from datetime import date, datetime
from typing import Final
from zoneinfo import ZoneInfo

ALMATY: Final = ZoneInfo("Asia/Almaty")


def almaty_day(moment: datetime) -> date:
    """The Asia/Almaty calendar day of an aware moment (analytics.md §2: days are Almaty days)."""
    if moment.tzinfo is None:
        raise ValueError("almaty_day needs an aware datetime")
    return moment.astimezone(ALMATY).date()
