from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.modules.users.application.dto import AdminLegalHoldDto
from app.modules.users.application.mappers.admin_legal_hold_mapper import admin_legal_hold
from app.modules.users.domain.entities import NewLegalHold
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import UserNotFoundError
from app.modules.users.domain.interfaces.repositories import (
    AccountHoldRepository,
    AdminUserRepository,
    LegalHoldRepository,
    UnitOfWork,
)
from app.modules.users.domain.rules.legal_holds import hold_target


class CreateLegalHoldUseCase:
    """`admin_users_create_legal_hold` (users.admin.yaml; BRQ-13 A11, R6; BRQ-02 A8; DEC-C2).

    Roles: super_admin, admin, moderator. Lock order: the users row. Only an app account can
    be held (`USER_NOT_FOUND` otherwise). The request is mapped to the table by
    `hold_target`: a case keeps that case's evidence (module `reports`); without a case the hold
    names the account. The hold is read by the erasure job, so one placed on a running deletion
    shows in its `held_scopes`. Audited with the reason, last, in the same transaction.
    """

    def __init__(
        self,
        accounts: AccountHoldRepository,
        holds: LegalHoldRepository,
        users: AdminUserRepository,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._holds = holds
        self._users = users
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, user_id: UUID, reason: str, case_id: UUID | None
    ) -> AdminLegalHoldDto:
        now = self._clock()
        try:
            account = (await self._accounts.lock_accounts([user_id])).get(user_id)
            if account is None or account.role is not UserRole.USER:
                raise UserNotFoundError()
            target = hold_target(reason, case_id)
            record = await self._holds.insert_legal_hold(
                user_id,
                NewLegalHold(
                    reason=reason,
                    case_id=case_id,
                    placed_by=principal.user_id,
                    placed_at=now,
                    scope=target.scope,
                    held_module=target.held_module,
                    held_object_type=target.held_object_type,
                    held_object_ids=target.held_object_ids,
                ),
            )
            staff = await self._users.get_staff_refs([principal.user_id])
            hold = admin_legal_hold(record, staff)
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="users.legal_hold.placed",
                module="users",
                object_type="user",
                object_id=user_id,
                case_id=case_id,
                reason=reason,
                details={
                    "hold_id": str(record.id),
                    "held_module": target.held_module,
                    "held_object_type": target.held_object_type,
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return hold
