from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.audit import AuditActionInput, AuditService
from app.modules.audits.application.dto import SystemModerationAction
from app.modules.audits.domain.rules.entry_actor import SYSTEM_ACTOR

MODERATION_ACTION_APPLIED_ACTION = "reports.moderation_action.applied"


class RecordSystemModerationActionUseCase:
    """`reports.moderation_action.applied` with `actor_kind = system`: an action entry with
    actor system (an automated hide or a scheduled ban start; BRQ-13 R6). Staff actions are
    logged synchronously by the admin use case (admin-surface CR 14)."""

    def __init__(self, audit: AuditService) -> None:
        self._audit = audit

    async def execute(self, session: AsyncSession, action: SystemModerationAction) -> None:
        await self._audit.record_action(
            session,
            AuditActionInput(
                actor=SYSTEM_ACTOR,
                action=MODERATION_ACTION_APPLIED_ACTION,
                module="reports",
                object_type="moderation_action",
                object_id=action.action_id,
                case_id=action.case_id,
                rule_code=action.rule_code,
                details={
                    "outbox_id": action.outbox_id,
                    "action_type": action.action_type,
                    "target_type": action.target_type,
                    "target_id": action.target_id,
                    "severity": action.severity,
                    "applied_at": action.occurred_at,
                },
            ),
        )
