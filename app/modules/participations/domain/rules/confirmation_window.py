"""Time rules of BRQ-05: the confirmation window, the release and the late withdrawal."""

from datetime import datetime, timedelta

CONFIRMATION_OPENS_BEFORE_START = timedelta(hours=24)
RELEASE_OPENS_BEFORE_START = timedelta(hours=2)
LATE_WITHDRAWAL_BEFORE_START = timedelta(hours=2)
CHANGE_EXEMPTION = timedelta(hours=24)


def confirmation_opens_at(start_at: datetime) -> datetime:
    """The window is `[start - 24 h, start)` (BRQ-05 R7)."""
    return start_at - CONFIRMATION_OPENS_BEFORE_START


def release_allowed_from(start_at: datetime) -> datetime:
    """The Organizer may release unconfirmed participants from `start - 2 h` (BRQ-05 R8)."""
    return start_at - RELEASE_OPENS_BEFORE_START


def is_late_withdrawal(
    *, now: datetime, start_at: datetime, last_material_change_at: datetime | None
) -> bool:
    """Leaving `< 2 h` before start is late unless the date, time or place changed within the last
    24 h (BRQ-05 A8, R9, AC12; D-P6)."""
    if now < start_at - LATE_WITHDRAWAL_BEFORE_START:
        return False
    return last_material_change_at is None or now - last_material_change_at > CHANGE_EXEMPTION


def is_after_organizer_change(*, now: datetime, last_material_change_at: datetime | None) -> bool:
    """The date, time or place changed within the last 24 h: `participation.ended`
    `after_organizer_change` (BRQ-05 A8; BRQ-02 A5), read from the counter row in the leave
    transaction."""
    return last_material_change_at is not None and now - last_material_change_at <= CHANGE_EXEMPTION
