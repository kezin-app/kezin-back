"""The planned maintenance window shown to clients (BRQ-01 S9 step 5, R19, AC23; CA-1).

The window is visible from 24 hours before its start until its end. The 24 hour lead and the
7 day maximum are code constants (PROPOSED in BRQ-01, adjustable by a release).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from app.modules.app_configs.domain.exceptions import MaintenanceWindowInvalidError

VISIBLE_LEAD: Final = timedelta(hours=24)
MAX_WINDOW: Final = timedelta(days=7)


@dataclass(frozen=True)
class VisibleMaintenance:
    starts_at: datetime
    ends_at: datetime
    is_active: bool


def visible_maintenance(
    starts_at: datetime | None, ends_at: datetime | None, now: datetime
) -> VisibleMaintenance | None:
    """The window when `starts_at - 24 h <= now < ends_at`, else `None`. `is_active` is
    `starts_at <= now < ends_at`."""
    if starts_at is None or ends_at is None:
        return None
    if not starts_at - VISIBLE_LEAD <= now < ends_at:
        return None
    return VisibleMaintenance(starts_at=starts_at, ends_at=ends_at, is_active=starts_at <= now)


def check_maintenance_window(
    starts_at: datetime | None, ends_at: datetime | None, now: datetime
) -> None:
    """Both times `None` clears the window. Otherwise both are set, `starts_at < ends_at`,
    `ends_at > now` and `ends_at - starts_at <= MAX_WINDOW`; a past `starts_at` is allowed while
    the window runs. Raises `MaintenanceWindowInvalidError` naming `starts_at` when only
    `starts_at` is missing, else `ends_at`."""
    if starts_at is None and ends_at is None:
        return
    if starts_at is None:
        raise MaintenanceWindowInvalidError("starts_at")
    if (
        ends_at is None
        or not starts_at < ends_at
        or not ends_at > now
        or ends_at - starts_at > MAX_WINDOW
    ):
        raise MaintenanceWindowInvalidError("ends_at")
