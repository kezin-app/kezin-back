"""Rules of the daily active-user record `auth_user_activity_days` (auth.md §2.4; BRQ-13 S4)."""

import re
from datetime import date, datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

ACTIVITY_TIME_ZONE: Final = ZoneInfo("Asia/Almaty")
KZ_PHONE_PREFIX: Final = "+77"
ACTIVITY_DAYS_RETENTION: Final = timedelta(days=35)
# Changes whenever the counting rule changes. Rule v1: a user is active on an Asia/Almaty day
# when an app sign-in or refresh happened that day; `is_kz` is fixed by the first record of the
# day (phone `+77…` at that moment), so a phone verified later that day counts from the next day.
ACTIVE_USER_COUNT_METHOD_VERSION: Final = "auth-activity-v1"

_MONTH_PATTERN: Final = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def activity_day(at: datetime) -> date:
    """The Asia/Almaty calendar date of an activity at the aware instant `at`."""
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("the activity time must be timezone-aware")
    return at.astimezone(ACTIVITY_TIME_ZONE).date()


def is_kz_phone(phone: str | None) -> bool:
    """A user counts as KZ when their phone identity (E.164) starts with `+77`.

    auth.md §2.4 also names a "KZ region", which has no source yet (auth-design.md
    §Remaining assumption); a user without a phone identity is not KZ. The value is taken at
    the first record of the day and never updated (see `ACTIVE_USER_COUNT_METHOD_VERSION`).
    """
    return phone is not None and phone.startswith(KZ_PHONE_PREFIX)


def oldest_kept_activity_day(today: date) -> date:
    """Rows whose day is before this date are more than 35 days old and are purged."""
    return today - ACTIVITY_DAYS_RETENTION


def month_days(month: str) -> tuple[date, date]:
    """First and last day of a `YYYY-MM` month; any other text raises ValueError."""
    match = _MONTH_PATTERN.fullmatch(month)
    if match is None:
        raise ValueError(f"month must be YYYY-MM, got {month!r}")
    first = date(int(match.group(1)), int(match.group(2)), 1)
    if first.month == 12:
        return first, first.replace(day=31)
    return first, first.replace(month=first.month + 1) - timedelta(days=1)
