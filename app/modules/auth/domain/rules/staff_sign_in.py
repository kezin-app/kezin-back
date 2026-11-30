"""Staff sign-in rules (BRQ-13 A16, R11, 4.3; Decisions D-10, D-32).

Five failed sign-ins lock the account for 15 minutes, a staff session ends after 30 minutes
without activity and its access token lives 5 minutes. A password has at least 12 characters and
at most 72 bytes (the bcrypt input limit), and is not on the common-password list.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from app.modules.auth.domain.entities import StaffCredentials

MAX_FAILED_ATTEMPTS: Final = 5
LOCK_DURATION: Final = timedelta(minutes=15)
STAFF_IDLE_TTL: Final = timedelta(minutes=30)
STAFF_ACCESS_TOKEN_MINUTES: Final = 5
MIN_PASSWORD_CHARACTERS: Final = 12
MAX_PASSWORD_BYTES: Final = 72
STAFF_REFRESH_COOKIE: Final = "kezin_staff_refresh"
STAFF_COOKIE_PATH: Final = "/v1/admin/auth"


@dataclass(frozen=True, slots=True)
class FailedAttemptOutcome:
    """The counter and lock after one wrong password."""

    failed_attempts: int
    locked_until: datetime | None


def active_lock_end(credentials: StaffCredentials, now: datetime) -> datetime | None:
    """The end of the lock while it is in the future, else None."""
    if credentials.locked_until is not None and credentials.locked_until > now:
        return credentials.locked_until
    return None


def after_failed_attempt(credentials: StaffCredentials, now: datetime) -> FailedAttemptOutcome:
    """The fifth failure locks the account for 15 minutes and resets the counter."""
    attempts = credentials.failed_attempts + 1
    if attempts >= MAX_FAILED_ATTEMPTS:
        return FailedAttemptOutcome(failed_attempts=0, locked_until=now + LOCK_DURATION)
    return FailedAttemptOutcome(failed_attempts=attempts, locked_until=None)


def is_idle(last_activity: datetime | None, now: datetime) -> bool:
    """A staff session is idle when it has no activity key or its last activity is 30 minutes
    old (the key's own lifetime is the same 30 minutes)."""
    return last_activity is None or now - last_activity >= STAFF_IDLE_TTL


def idle_expires_at(last_activity: datetime) -> datetime:
    """Last activity + 30 minutes (BRQ-13 A16)."""
    return last_activity + STAFF_IDLE_TTL


def password_fits_bcrypt(password: str) -> bool:
    return len(password.encode("utf-8")) <= MAX_PASSWORD_BYTES


def is_acceptable_password(password: str, *, is_common: bool) -> bool:
    """At least 12 characters, at most 72 bytes, and not a common password."""
    return (
        len(password) >= MIN_PASSWORD_CHARACTERS
        and password_fits_bcrypt(password)
        and not is_common
    )


def normalize_common_password(password: str) -> str:
    """The form compared with the common-password list: case-folded."""
    return password.casefold()
