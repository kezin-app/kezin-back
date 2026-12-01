from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import AccountReader
from app.common.contracts.audit import AuditActionInput, AuditActor, AuditService
from app.modules.audits.application.dto import StaffSignedIn
from app.modules.audits.domain.exceptions import StaffRoleUnavailableError
from app.modules.audits.domain.rules.staff_role import staff_role_of

SIGNED_IN_ACTION = "auth.staff.signed_in"


class RecordStaffSignInUseCase:
    """`auth.staff.signed_in`: an action entry of the staff session (BRQ-13 R6, A17, AC13).

    The event carries no role, so it is read from `AccountReader` now (SPEC decision). For an
    emergency session `AuditService.record_action` also emits
    `audits.emergency_action.recorded` in the same transaction. Raises
    `StaffRoleUnavailableError` when the account is no longer a staff account.
    """

    def __init__(self, audit: AuditService, accounts: AccountReader) -> None:
        self._audit = audit
        self._accounts = accounts

    async def execute(self, session: AsyncSession, signed_in: StaffSignedIn) -> None:
        account = await self._accounts.get_account_summary(signed_in.user_id)
        role = None if account is None else staff_role_of(account.role)
        if role is None:
            raise StaffRoleUnavailableError
        actor = AuditActor(
            actor_kind="staff",
            actor_id=signed_in.user_id,
            actor_role=role,
            session_id=signed_in.session_id,
            is_emergency=signed_in.is_emergency,
        )
        await self._audit.record_action(
            session,
            AuditActionInput(
                actor=actor,
                action=SIGNED_IN_ACTION,
                module="auth",
                object_type="staff_session",
                object_id=signed_in.session_id,
                details={"outbox_id": signed_in.outbox_id, "signed_in_at": signed_in.at},
            ),
        )
