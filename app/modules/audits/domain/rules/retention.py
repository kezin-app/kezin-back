from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

ALMATY = ZoneInfo("Asia/Almaty")
ACCESS_LOG_RETENTION_MONTHS = 12


def purge_after(occurred_at: datetime) -> date:
    """The Almaty calendar day of the entry plus 12 months; the access log keeps an entry until
    that day has passed (BRQ-13 R7). 29 February becomes 28 February."""
    day = occurred_at.astimezone(ALMATY).date()
    months = day.year * 12 + day.month - 1 + ACCESS_LOG_RETENTION_MONTHS
    year, month = divmod(months, 12)
    month += 1
    try:
        return day.replace(year=year, month=month)
    except ValueError:
        return day.replace(year=year, month=month, day=28)


def almaty_day(moment: datetime) -> date:
    """The Almaty calendar day of a moment."""
    return moment.astimezone(ALMATY).date()


def almaty_day_bounds(day: date) -> tuple[datetime, datetime]:
    """The half-open interval `[start, end)` of an Almaty calendar day, as aware datetimes."""
    start = datetime.combine(day, time.min, tzinfo=ALMATY)
    return start, datetime.combine(day + timedelta(days=1), time.min, tzinfo=ALMATY)
