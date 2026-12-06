"""The weekly marketing run (BRQ-10 S2, R3, A7, A8, AC6, AC7, AC8; `notifications.md` §2
"Marketing", §7; Decisions Q-NOTIFICATIONS-4, D-20).

Monday 11:00 Asia/Almaty, outside quiet hours. Almaty is UTC+5 all year, so the UTC cron is
06:00 (SPEC N-7: cron is UTC); a test keeps the two in step through `zoneinfo`.
"""

from datetime import date, datetime, timedelta
from typing import Final
from uuid import UUID, uuid5

from app.modules.notifications.domain.rules.quiet_hours import ALMATY

SEND_MARKETING_RECOMMENDATIONS_JOB_NAME: Final = "notifications.send_marketing_recommendations"
SEND_MARKETING_RECOMMENDATIONS_CRON: Final = "0 6 * * 1"

# AC8: no more than 2 marketing pushes in any rolling 7-day window.
MARKETING_CAP: Final = 2
MARKETING_WINDOW: Final = timedelta(days=7)

# Consenting users handled by one job run; a full page requests the next one.
PAGE_SIZE: Final = 100
# Upcoming events asked for one city and category set: a few spare ones so a user can skip the
# events they organize or already joined.
CANDIDATE_LIMIT: Final = 5

OFFSET_ARG: Final = "offset"
WEEK_ARG: Final = "week"

_SOURCE_NAMESPACE: Final = UUID("2c9d7e10-5b84-4f6a-8e3d-91a7c0b4f322")


def week_start(now: datetime) -> date:
    """The Monday (Almaty date) of the run's week; the key of one weekly run."""
    local = now.astimezone(ALMATY).date()
    return local - timedelta(days=local.weekday())


def marketing_source_id(week: date) -> UUID:
    """One source id per weekly run: with `(source_outbox_id, user_id)` unique, a repeated run of
    the same week creates no second row for a user."""
    return uuid5(_SOURCE_NAMESPACE, f"marketing_recommendation:{week.isoformat()}")


def page_queueing_lock(week: date, offset: int) -> str:
    return f"{SEND_MARKETING_RECOMMENDATIONS_JOB_NAME}:{week.isoformat()}:{offset}"


def within_cap(sent_in_window: int) -> bool:
    return sent_in_window < MARKETING_CAP
