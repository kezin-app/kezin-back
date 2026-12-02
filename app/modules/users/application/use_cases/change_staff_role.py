from dataclasses import replace
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.after_commit import register_authorization_version_write
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.staff_credentials import StaffCredentialReader
from app.modules.users.application.dto import AdminStaffAccountDto
from app.modules.users.application.mappers.admin_staff_account_mapper import admin_staff_account
from app.modules.users.application.operations.ensure_not_last_super_admin_operation import (
    ensure_not_last_super_admin,
)
from app.modules.users.application.operations.lock_staff_account_operation import (
    lock_staff_account,
)
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import AdminStaffNotFoundError
from app.modules.users.domain.interfaces.repositories import StaffAccountRepository, UnitOfWork


class ChangeStaffRoleUseCase:
    """`admin_users_change_staff_role` (users.admin.yaml; BRQ-13 4.2, R11, R6).

    Roles: super_admin. Lock order: the target's users row with every super admin row. The
    target must be a staff row (`ADMIN_STAFF_NOT_FOUND`); a super admin cannot change their own
    role (`ADMIN_STAFF_SELF_CHANGE_FORBIDDEN`); the last active super admin cannot be demoted
    (`ADMIN_STAFF_LAST_SUPER_ADMIN`). A request for the role the account already has writes and
    audits nothing. Otherwise the role is written with `authorization_version + 1`, which makes
    every issued token fail on its version; the new version reaches Redis only after the
    commit (retro X6). No `auth.session.revoked` is emitted: the tokens fail on the version.
    Audited with the reason, last.
    """

    def __init__(
        self,
        accounts: StaffAccountRepository,
        credentials: StaffCredentialReader,
        access_state: AccessStateStore,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._credentials = credentials
        self._access_state = access_state
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, user_id: UUID, role: UserRole, reason: str
    ) -> AdminStaffAccountDto:
        now = self._clock()
        try:
            target, locked = await lock_staff_account(
                self._accounts, user_id, actor_id=principal.user_id
            )
            if target.role is not role:
                await ensure_not_last_super_admin(self._credentials, target, locked)
                version = await self._accounts.change_staff_role(user_id, role, now)
                register_authorization_version_write(
                    self._session, self._access_state, user_id, version
                )
                await audit_write(
                    self._audit,
                    self._session,
                    principal,
                    action="users.staff_account.role_changed",
                    module="users",
                    object_type="staff_account",
                    object_id=user_id,
                    reason=reason,
                    details={"from": target.role.value, "to": role.value},
                )
            state = (await self._credentials.get_staff_accounts([user_id])).get(user_id)
            if state is None:
                raise AdminStaffNotFoundError()
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return admin_staff_account(replace(target, role=role), state)
