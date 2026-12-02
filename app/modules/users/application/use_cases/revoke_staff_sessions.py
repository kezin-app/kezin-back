from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.contracts.staff_credentials import (
    StaffCredentialService,
    StaffCredentialsNotFound,
)
from app.modules.users.application.operations.lock_staff_account_operation import (
    lock_staff_account,
)
from app.modules.users.domain.exceptions import AdminStaffNotFoundError
from app.modules.users.domain.interfaces.repositories import StaffAccountRepository, UnitOfWork


class RevokeStaffSessionsUseCase:
    """`admin_users_revoke_staff_sessions` (users.admin.yaml; BRQ-13 R11, A16, R6).

    Roles: super_admin. Lock order: the users rows, then the credentials and sessions inside
    `StaffCredentialService.revoke_staff_sessions`. The target must be a staff row
    (`ADMIN_STAFF_NOT_FOUND`). Returns the number of sessions revoked. Audited with the reason
    and the count, last.
    """

    def __init__(
        self,
        accounts: StaffAccountRepository,
        credentials: StaffCredentialService,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._accounts = accounts
        self._credentials = credentials
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work

    async def execute(self, principal: StaffPrincipal, user_id: UUID, reason: str) -> int:
        try:
            await lock_staff_account(self._accounts, user_id)
            try:
                revoked = await self._credentials.revoke_staff_sessions(self._session, user_id)
            except StaffCredentialsNotFound:
                raise AdminStaffNotFoundError() from None
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="users.staff_account.sessions_revoked",
                module="users",
                object_type="staff_account",
                object_id=user_id,
                reason=reason,
                details={"revoked_sessions": revoked},
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return revoked
