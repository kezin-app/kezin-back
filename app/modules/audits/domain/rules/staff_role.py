from typing import get_args

from app.common.contracts.accounts import AccountRole, StaffRole

_STAFF_ROLES: dict[AccountRole, StaffRole] = {role: role for role in get_args(StaffRole)}


def staff_role_of(role: AccountRole) -> StaffRole | None:
    """The staff role of an account role, or none for an ordinary user."""
    return _STAFF_ROLES.get(role)
