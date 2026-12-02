from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.contracts.staff_credentials import (
    StaffCredentialReader,
    StaffCredentialService,
    StaffCredentialsNotFound,
)
from app.modules.users.application.dto import AdminStaffAccountDto
from app.modules.users.application.mappers.admin_staff_account_mapper import admin_staff_account
from app.modules.users.application.operations.ensure_not_last_super_admin_operation import (
    ensure_not_last_super_admin,
)
from app.modules.users.application.operations.lock_staff_account_operation import (
    lock_staff_account,
)
from app.modules.users.domain.exceptions import AdminStaffNotFoundError
from app.modules.users.domain.interfaces.repositories import StaffAccountRepository, UnitOfWork


class DisableStaffAccountUseCase:
    """`admin_users_disable_staff_account` (users.admin.yaml; BRQ-13 4.2, R11, R6; Decision
    Q-ADMIN-USERS-4).

    Roles: super_admin. Lock order: the users rows (target and super admins), then the
    credentials and sessions inside `StaffCredentialService.disable`, which also revokes every
    staff session. The target must be a staff row (`ADMIN_STAFF_NOT_FOUND`); disabling oneself is
    `ADMIN_STAFF_SELF_CHANGE_FORBIDDEN`; disabling the last active super admin is
    `ADMIN_STAFF_LAST_SUPER_ADMIN`. Audited with the reason, last.
    """

    def __init__(
        self,
        accounts: StaffAccountRepository,
        credentials: StaffCredentialService,
        reader: StaffCredentialReader,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._accounts = accounts
        self._credentials = credentials
        self._reader = reader
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work

    async def execute(
        self, principal: StaffPrincipal, user_id: UUID, reason: str
    ) -> AdminStaffAccountDto:
        try:
            target, locked = await lock_staff_account(
                self._accounts, user_id, actor_id=principal.user_id
            )
            await ensure_not_last_super_admin(self._reader, target, locked)
            try:
                await self._credentials.disable(self._session, user_id)
            except StaffCredentialsNotFound:
                raise AdminStaffNotFoundError() from None
            state = (await self._reader.get_staff_accounts([user_id])).get(user_id)
            if state is None:
                raise AdminStaffNotFoundError()
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="users.staff_account.disabled",
                module="users",
                object_type="staff_account",
                object_id=user_id,
                reason=reason,
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return admin_staff_account(target, state)
