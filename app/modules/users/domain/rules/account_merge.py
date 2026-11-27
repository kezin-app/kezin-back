"""When a provisional account may be closed into an existing account (BRQ-01 A12, AC8).

Aligned with auth story 2-7: the provisional account must be an `active` app user, and the
target must not be erased or merged. A `deletion_requested` target is accepted here; auth's
second read after the merge answers ACCOUNT_DELETION_PENDING.
"""

from app.modules.users.domain.entities import LockedAccount
from app.modules.users.domain.enums import UserRole, UserStatus


def may_close_provisional_account(provisional: LockedAccount, target: LockedAccount) -> bool:
    return (
        provisional.user_id != target.user_id
        and provisional.role == UserRole.USER
        and provisional.derived.status == UserStatus.ACTIVE
        and target.derived.status != UserStatus.DELETED
    )
