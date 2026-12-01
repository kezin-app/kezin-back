from collections.abc import Mapping
from uuid import UUID

from app.modules.users.domain.entities import StaffRow
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import (
    AdminStaffNotFoundError,
    AdminStaffSelfChangeForbiddenError,
)
from app.modules.users.domain.interfaces.repositories import StaffAccountRepository


async def lock_staff_account(
    accounts: StaffAccountRepository,
    user_id: UUID,
    *,
    actor_id: UUID | None = None,
) -> tuple[StaffRow, Mapping[UUID, StaffRow]]:
    """Locks the target's users row together with every super admin row (ascending id), the
    first step of every staff account change (lock order: users rows, then the credentials of the
    target, then its sessions).

    Raises `ADMIN_STAFF_NOT_FOUND` when the id is not a staff row, and, with `actor_id`,
    `ADMIN_STAFF_SELF_CHANGE_FORBIDDEN` when the target is the caller. Returns the target and the
    locked rows.
    """
    locked = await accounts.lock_staff_rows(user_id)
    target = locked.get(user_id)
    if target is None or target.role is UserRole.USER:
        raise AdminStaffNotFoundError()
    if actor_id is not None and actor_id == user_id:
        raise AdminStaffSelfChangeForbiddenError()
    return target, locked
