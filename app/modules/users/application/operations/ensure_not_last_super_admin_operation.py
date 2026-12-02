from collections.abc import Mapping
from uuid import UUID

from app.common.contracts.staff_credentials import StaffCredentialReader
from app.modules.users.domain.entities import StaffRow
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import AdminStaffLastSuperAdminError
from app.modules.users.domain.rules.staff_accounts import other_active_super_admins


async def ensure_not_last_super_admin(
    credentials: StaffCredentialReader,
    target: StaffRow,
    locked: Mapping[UUID, StaffRow],
) -> None:
    """Refuses a change that would leave no active super admin: the target is a super admin and
    no other locked super admin can sign in (`ADMIN_STAFF_LAST_SUPER_ADMIN`). The rows are locked
    by the caller, so two concurrent changes cannot both pass."""
    if target.role is not UserRole.SUPER_ADMIN:
        return
    super_admin_ids = [row.user_id for row in locked.values() if row.role is UserRole.SUPER_ADMIN]
    accounts = await credentials.get_staff_accounts(super_admin_ids)
    states = {user_id: account.account_state for user_id, account in accounts.items()}
    if other_active_super_admins(locked.values(), states, excluding=target.user_id) == 0:
        raise AdminStaffLastSuperAdminError()
