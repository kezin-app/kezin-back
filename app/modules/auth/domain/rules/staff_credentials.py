"""Staff credential rules (BRQ-13 4.3, A16, A17; auth.md §2.3)."""

from datetime import datetime, timedelta
from typing import Final, Literal

from app.modules.auth.domain.entities import StaffCredentials

# A setup link lives 72 hours (Decision D-10).
SETUP_TOKEN_TTL: Final = timedelta(hours=72)

StaffAccountStateName = Literal["invited", "active", "locked", "disabled"]


def normalize_staff_email(email: str) -> str:
    """The stored form of a staff e-mail: trimmed and lower-cased (unique, auth.md §2.3)."""
    return email.strip().lower()


def staff_account_state(credentials: StaffCredentials, now: datetime) -> StaffAccountStateName:
    """`disabled` when `disabled_at` is set; else `locked` while `locked_until` is in the
    future; else `invited` while no password is set; else `active`."""
    if credentials.disabled_at is not None:
        return "disabled"
    if credentials.locked_until is not None and credentials.locked_until > now:
        return "locked"
    if credentials.password_hash is None:
        return "invited"
    return "active"
