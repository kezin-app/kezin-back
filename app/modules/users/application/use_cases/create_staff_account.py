from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.admin.setup_link import SetupLinkBuilder
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.staff_credentials import StaffCredentialService, StaffEmailTaken
from app.modules.users.application.dto import (
    AdminStaffAccountCreatedDto,
    AdminStaffAccountDto,
    AdminStaffSetupLinkDto,
)
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import AdminStaffEmailTakenError
from app.modules.users.domain.interfaces.repositories import StaffAccountRepository, UnitOfWork
from app.modules.users.domain.rules.staff_accounts import ensure_emergency_role


class CreateStaffAccountUseCase:
    """`admin_users_create_staff_account` (users.admin.yaml; BRQ-13 4.2, 4.3, A17, R11).

    Roles: super_admin. `is_emergency` only with the role `super_admin`
    (`ADMIN_STAFF_EMERGENCY_ROLE_INVALID`). The setup link base is checked first, so a missing
    `ADMIN_APP_BASE_URL` writes nothing. Lock order: the new users row, then
    `StaffCredentialService.create_credentials` (a used e-mail is `ADMIN_STAFF_EMAIL_TAKEN` and
    the users row is rolled back with the transaction). The response carries the account
    (`invited`) and the one-time setup link; the link is never logged or stored. The action is
    audited, last, without the e-mail (it is not personal data to repeat in the log).
    """

    def __init__(
        self,
        accounts: StaffAccountRepository,
        credentials: StaffCredentialService,
        links: SetupLinkBuilder,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._credentials = credentials
        self._links = links
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self,
        principal: StaffPrincipal,
        *,
        email: str,
        display_name: str,
        role: UserRole,
        is_emergency: bool,
    ) -> AdminStaffAccountCreatedDto:
        ensure_emergency_role(role, is_emergency)
        self._links.require_configured()
        now = self._clock()
        try:
            row = await self._accounts.insert_staff_user(role, display_name, now)
            try:
                invite = await self._credentials.create_credentials(
                    self._session, row.user_id, email, is_emergency
                )
            except StaffEmailTaken:
                raise AdminStaffEmailTakenError() from None
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="users.staff_account.created",
                module="users",
                object_type="staff_account",
                object_id=row.user_id,
                details={"role": role.value, "is_emergency": is_emergency},
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return AdminStaffAccountCreatedDto(
            account=AdminStaffAccountDto(
                user_id=row.user_id,
                display_name=display_name,
                email=email.strip().lower(),
                role=role,
                is_emergency=is_emergency,
                account_state="invited",
                last_sign_in_at=None,
                created_at=now,
            ),
            setup=AdminStaffSetupLinkDto(
                setup_url=self._links.build(invite.setup_token), expires_at=invite.expires_at
            ),
        )
