"""Quiet hours (BRQ-10 A7; `notifications.md` §2 "Quiet hours"; Decision D-20).

From 23:00 to 08:00 Asia/Almaty the push of N1, N9, N12, N15 and marketing waits until 08:00;
the center item exists at once. The zone comes from `zoneinfo`, never a fixed offset (SPEC N-7).
"""

from datetime import datetime, time, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from app.modules.notifications.domain.enums import NotificationType
from app.modules.notifications.domain.rules.catalog import QUIET_HOUR_TYPES

ALMATY: Final = ZoneInfo("Asia/Almaty")
QUIET_START: Final = time(23, 0)
QUIET_END: Final = time(8, 0)


def held_until(notification_type: NotificationType, now: datetime) -> datetime | None:
    """The next 08:00 Almaty when the type is held and `now` is in quiet hours, else None."""
    if notification_type not in QUIET_HOUR_TYPES:
        return None
    local = now.astimezone(ALMATY)
    if QUIET_END <= local.time() < QUIET_START:
        return None
    release_day = local.date() if local.time() < QUIET_END else local.date() + timedelta(days=1)
    return datetime.combine(release_day, QUIET_END, tzinfo=ALMATY)
