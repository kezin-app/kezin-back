"""The "last checked" date of a place and its 90-day flag (BRQ-13 S6 step 2; Decision D-13)."""

from datetime import date, datetime, timedelta

from app.modules.places.domain.rules.opening_hours import LOCAL_ZONE

STALE_AFTER_DAYS = 90


def stale_before(today: date) -> date:
    """A place whose `checked_at` is null or earlier than this date is not checked for 90 days."""
    return today - timedelta(days=STALE_AFTER_DAYS)


def is_not_checked_90_days(checked_at: date | None, today: date) -> bool:
    return checked_at is None or checked_at < stale_before(today)


def local_today(now: datetime) -> date:
    """Today's date in Asia/Almaty for an instant."""
    return now.astimezone(LOCAL_ZONE).date()


def next_checked_at(
    current: date | None, today: date, *, hours_changed: bool, confirm_checked: bool
) -> date | None:
    """`checked_at` after an update: today when hours, exceptions or access rules changed or the
    curator confirmed the information (Decision D-13), else unchanged."""
    return today if hours_changed or confirm_checked else current
