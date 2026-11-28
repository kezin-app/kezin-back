"""Which moderation action adds which account hold (users.md §2.1a writers, §6.2; BRQ-13 A6, A7).

Pure: no I/O. Only `suspend` and `ban` change an account; a warning, a restriction and every
other action type belong to other modules and change nothing here.
"""

from datetime import datetime
from typing import Final

from app.modules.users.domain.enums import AccountHoldKind

ACCOUNT_TARGET_TYPE: Final = "user"
SUSPEND_ACTION: Final = "suspend"
BAN_ACTION: Final = "ban"

_HOLD_BY_ACTION: Final = {
    SUSPEND_ACTION: AccountHoldKind.SUSPENSION,
    BAN_ACTION: AccountHoldKind.BAN,
}


def hold_kind_for_action(action_type: str, target_type: str) -> AccountHoldKind | None:
    """The hold an applied action adds, or `None` when the target is not an account or the
    action does not restrict the account."""
    if target_type != ACCOUNT_TARGET_TYPE:
        return None
    return _HOLD_BY_ACTION.get(action_type)


def flags_suspected_minor(kind: AccountHoldKind | None, is_suspected_minor: bool) -> bool:
    """The suspected-minor suspension also flags the identity hashes for 30 days (BRQ-01 A15)."""
    return is_suspected_minor and kind is AccountHoldKind.SUSPENSION


def hold_reason_code(rule_code: str | None) -> str | None:
    """`status_reason_<code>` keys are lowercase: `P19` is stored as `p19`; none stays none."""
    return rule_code.lower() if rule_code else None


def is_stale_action(starts_at: datetime, ends_at: datetime | None, now: datetime) -> bool:
    """A replayed or late action must not restrict the account again: its window has already
    ended, or it ends before it starts. An open-ended action (`ends_at` null) is never stale."""
    return ends_at is not None and (ends_at <= now or ends_at < starts_at)
