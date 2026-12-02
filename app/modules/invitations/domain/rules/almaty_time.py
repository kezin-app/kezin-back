"""The Asia/Almaty calendar (Decision Q-INVITATIONS-3): preview dates and the daily limit."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

ALMATY = ZoneInfo("Asia/Almaty")


def almaty_date(moment: datetime) -> date:
    return moment.astimezone(ALMATY).date()
