"""Case number `KZ-<year>-<6 digits>` (BRQ-11 R2; D-21: the year is Asia/Almaty)."""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

CASE_NUMBER_PATTERN = re.compile(r"^KZ-\d{4}-\d{6}$")
CASE_NUMBER_TIMEZONE = ZoneInfo("Asia/Almaty")
MAX_COUNTER_VALUE = 999_999


def case_number_year(created_at: datetime) -> int:
    return created_at.astimezone(CASE_NUMBER_TIMEZONE).year


def format_case_number(year: int, value: int) -> str:
    if not 1 <= value <= MAX_COUNTER_VALUE:
        raise ValueError("case counter value out of range")
    return f"KZ-{year:04d}-{value:06d}"
