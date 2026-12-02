from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.modules.events.domain.enums import TimeGroup

ALMATY = ZoneInfo("Asia/Almaty")
SATURDAY = 5  # date.weekday()
SUNDAY = 6

# Rank of each group in the feed order (today first).
TIME_GROUP_ORDER: dict[TimeGroup, int] = {
    TimeGroup.TODAY: 0,
    TimeGroup.TOMORROW: 1,
    TimeGroup.THIS_WEEKEND: 2,
    TimeGroup.LATER: 3,
}


def almaty_date(moment: datetime) -> date:
    return moment.astimezone(ALMATY).date()


def end_of_week(today: date) -> date:
    """The Sunday of the week `today` is in (weeks run Monday to Sunday)."""
    return today + timedelta(days=SUNDAY - today.weekday())


def time_group(start_at: datetime, now: datetime) -> TimeGroup:
    """The feed group of an event in Asia/Almaty (BRQ-03 S1.2).

    An event that started less than 30 minutes ago is still `today` (it may have started the
    evening before in local time). A Saturday or Sunday of the current week that is neither today
    nor tomorrow is `this_weekend`; every other day is `later`.
    """
    today = almaty_date(now)
    day = almaty_date(start_at)
    if day <= today:
        return TimeGroup.TODAY
    if day == today + timedelta(days=1):
        return TimeGroup.TOMORROW
    if day.weekday() in (SATURDAY, SUNDAY) and day <= end_of_week(today):
        return TimeGroup.THIS_WEEKEND
    return TimeGroup.LATER
