from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.audit import AuditActionInput, AuditService
from app.modules.audits.application.dto import StaffLocked
from app.modules.audits.domain.rules.entry_actor import SYSTEM_ACTOR

LOCKED_ACTION = "auth.staff.locked"


class RecordStaffLockoutUseCase:
    """`auth.staff.locked`: an action entry with actor system; the locked account is the object
    (BRQ-13 R6)."""

    def __init__(self, audit: AuditService) -> None:
        self._audit = audit

    async def execute(self, session: AsyncSession, locked: StaffLocked) -> None:
        await self._audit.record_action(
            session,
            AuditActionInput(
                actor=SYSTEM_ACTOR,
                action=LOCKED_ACTION,
                module="auth",
                object_type="staff_account",
                object_id=locked.user_id,
                details={
                    "outbox_id": locked.outbox_id,
                    "locked_until": locked.locked_until,
                    "locked_at": locked.at,
                },
            ),
        )
