from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.admin.setup_link import SetupLinkBuilder
from app.common.authorization.entities import StaffPrincipal
from app.common.contracts.staff_credentials import (
    StaffCredentialService,
    StaffCredentialsNotFound,
)
from app.modules.users.application.dto import AdminStaffSetupLinkDto
from app.modules.users.application.operations.lock_staff_account_operation import (
    lock_staff_account,
)
from app.modules.users.domain.exceptions import AdminStaffNotFoundError
from app.modules.users.domain.interfaces.repositories import StaffAccountRepository, UnitOfWork


class ReissueStaffSetupLinkUseCase:
    """`admin_users_reissue_staff_setup_link` (users.admin.yaml; BRQ-13 4.3, R11, A16, R6;
    Decision D-33).

    Roles: super_admin. Lock order: the users rows, then the credentials and sessions inside
    `StaffCredentialService.reissue_setup_link`: the password stops working, earlier links and
    the lock are voided and every session is revoked. The target must be a staff row
    (`ADMIN_STAFF_NOT_FOUND`). The link base is checked first. The link is returned once and is
    neither logged nor stored; the audit entry has the reason only. A super admin may re-issue
    their own link.
    """

    def __init__(
        self,
        accounts: StaffAccountRepository,
        credentials: StaffCredentialService,
        links: SetupLinkBuilder,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._accounts = accounts
        self._credentials = credentials
        self._links = links
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work

    async def execute(
        self, principal: StaffPrincipal, user_id: UUID, reason: str
    ) -> AdminStaffSetupLinkDto:
        self._links.require_configured()
        try:
            await lock_staff_account(self._accounts, user_id)
            try:
                invite = await self._credentials.reissue_setup_link(self._session, user_id)
            except StaffCredentialsNotFound:
                raise AdminStaffNotFoundError() from None
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="users.staff_account.setup_link_reissued",
                module="users",
                object_type="staff_account",
                object_id=user_id,
                reason=reason,
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return AdminStaffSetupLinkDto(
            setup_url=self._links.build(invite.setup_token), expires_at=invite.expires_at
        )
