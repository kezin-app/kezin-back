"""The derived account status (AD-10; users.md §2.1a; BRQ-01 4.6).

The status is the highest-precedence active hold: `deleted` (a `merge` hold or `deleted_at`
set) > `deletion_requested` (`deletion`, `age_check`) > `banned` > `suspended` > `active`.
A hold is active while it is not released and has not ended. Among holds of the same rank the
most recently created one decides, as in the users-schema migration.
"""

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Final

from app.modules.users.domain.entities import AccountHold, DerivedAccountStatus
from app.modules.users.domain.enums import AccountHoldKind, UserStatus

STATUS_BY_HOLD_KIND: Final[Mapping[AccountHoldKind, UserStatus]] = {
    AccountHoldKind.MERGE: UserStatus.DELETED,
    AccountHoldKind.DELETION: UserStatus.DELETION_REQUESTED,
    AccountHoldKind.AGE_CHECK: UserStatus.DELETION_REQUESTED,
    AccountHoldKind.BAN: UserStatus.BANNED,
    AccountHoldKind.SUSPENSION: UserStatus.SUSPENDED,
}
STATUS_PRECEDENCE: Final[Mapping[UserStatus, int]] = {
    UserStatus.DELETED: 4,
    UserStatus.DELETION_REQUESTED: 3,
    UserStatus.BANNED: 2,
    UserStatus.SUSPENDED: 1,
    UserStatus.ACTIVE: 0,
}
RELEASABLE_HOLD_KINDS: Final = frozenset({AccountHoldKind.SUSPENSION, AccountHoldKind.BAN})

ACTIVE_STATUS: Final = DerivedAccountStatus(
    status=UserStatus.ACTIVE, status_until=None, status_reason_code=None, status_case_id=None
)


def is_hold_active(hold: AccountHold, now: datetime) -> bool:
    return hold.released_at is None and (hold.ends_at is None or hold.ends_at > now)


def derive_account_status(
    holds: Iterable[AccountHold], deleted_at: datetime | None, now: datetime
) -> DerivedAccountStatus:
    active = [hold for hold in holds if is_hold_active(hold, now)]
    deciding = max(
        active,
        key=lambda hold: (STATUS_PRECEDENCE[STATUS_BY_HOLD_KIND[hold.kind]], hold.created_at),
        default=None,
    )
    if deleted_at is not None and (deciding is None or deciding.kind != AccountHoldKind.MERGE):
        return DerivedAccountStatus(UserStatus.DELETED, None, None, None)
    if deciding is None:
        return ACTIVE_STATUS
    return DerivedAccountStatus(
        status=STATUS_BY_HOLD_KIND[deciding.kind],
        status_until=deciding.ends_at,
        status_reason_code=deciding.reason_code,
        status_case_id=deciding.case_id,
    )
