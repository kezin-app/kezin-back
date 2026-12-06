from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.modules.notifications.domain.interfaces.repositories import (
    StaffPushTokenRepository,
    UnitOfWork,
)
from app.modules.notifications.domain.rules.staff_push_tokens import (
    DELETE_STAFF_PUSH_TOKEN_AUDIT_ACTION,
    STAFF_PUSH_TOKEN_AUDIT_OBJECT_TYPE,
)


class DeleteStaffPushTokenUseCase:
    """`admin_notifications_delete_staff_push_token` (notifications.admin.yaml; BRQ-13 A2, R11;
    Decision D-35).

    Deletes the web-push token of the caller's staff session. Idempotent: no token is a success
    that writes nothing. A removed token is audited (`AuditService.record_action`, last) and
    committed with the deletion; the audit entry never holds the token."""

    def __init__(
        self,
        tokens: StaffPushTokenRepository,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._tokens = tokens
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work

    async def execute(self, principal: StaffPrincipal) -> None:
        try:
            token_id = await self._tokens.delete_for_session(principal.session_id)
            if token_id is None:
                return
            await audit_write(
                self._audit,
                self._session,
                principal,
                action=DELETE_STAFF_PUSH_TOKEN_AUDIT_ACTION,
                module="notifications",
                object_type=STAFF_PUSH_TOKEN_AUDIT_OBJECT_TYPE,
                object_id=token_id,
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
