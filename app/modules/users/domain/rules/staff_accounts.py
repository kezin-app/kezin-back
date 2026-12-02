"""Staff account rules (BRQ-13 4.2, 4.3, A17, R11; admin foundation story 13-10)."""

from collections.abc import Iterable, Mapping
from typing import Final
from uuid import UUID

from app.modules.users.domain.entities import StaffRow
from app.modules.users.domain.enums import UserRole, UserStatus
from app.modules.users.domain.exceptions import AdminStaffEmergencyRoleInvalidError

# An account that can sign in now or after a short lock. `invited` has no password yet and a
# `disabled` account cannot sign in, so neither counts as an active super admin.
ACTIVE_ACCOUNT_STATES: Final = frozenset({"active", "locked"})
LIST_SORT_KEYS: Final = ("created_at", "role", "last_sign_in_at")


def ensure_emergency_role(role: UserRole, is_emergency: bool) -> None:
    """The emergency account is a super admin (A17)."""
    if is_emergency and role is not UserRole.SUPER_ADMIN:
        raise AdminStaffEmergencyRoleInvalidError()


def other_active_super_admins(
    rows: Iterable[StaffRow],
    account_states: Mapping[UUID, str],
    *,
    excluding: UUID,
) -> int:
    """How many super admins other than `excluding` can sign in: their users status is `active`
    and their account state is `active` or `locked`."""
    return sum(
        1
        for row in rows
        if row.role is UserRole.SUPER_ADMIN
        and row.user_id != excluding
        and row.status is UserStatus.ACTIVE
        and account_states.get(row.user_id) in ACTIVE_ACCOUNT_STATES
    )
