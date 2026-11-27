"""The 18+ rule of registration (BRQ-01 R10, A14; BR-001).

Age is counted in whole years on the registration date in Asia/Almaty: a person whose 18th
birthday is that date passes. A birthday on 29 February is reached on 1 March in other years.
"""

from datetime import date, datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

ALMATY: Final = ZoneInfo("Asia/Almaty")
MINIMUM_AGE_YEARS: Final = 18
IDENTITY_FLAG_DURATION: Final = timedelta(days=30)


def almaty_date(at: datetime) -> date:
    """The calendar date in Asia/Almaty at an aware moment."""
    return at.astimezone(ALMATY).date()


def age_in_years(date_of_birth: date, on: date) -> int:
    """Whole years from `date_of_birth` to `on`; negative for a date of birth after `on`."""
    years = on.year - date_of_birth.year
    if (on.month, on.day) < (date_of_birth.month, date_of_birth.day):
        years -= 1
    return years


def is_of_minimum_age(date_of_birth: date, at: datetime) -> bool:
    return age_in_years(date_of_birth, almaty_date(at)) >= MINIMUM_AGE_YEARS
