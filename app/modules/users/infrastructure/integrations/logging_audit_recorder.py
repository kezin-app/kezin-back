"""INTERIM (epic 13): stands in for audits `AuditService` until the audits epic.

Logs one structured line per entry and writes nothing, so it is a release gate (G-AUDIT), not a
product behaviour: no environment but local development runs the admin stories before epic 9.
"""

import logging
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.audit import AuditAccessInput, AuditActionInput, AuditActor

logger = logging.getLogger(__name__)


class LoggingAuditRecorder:
    """INTERIM (epic 13): stands in for audits `AuditService` until the audits epic.

    Logs the action or access kind, the actor id and role, the module and object ids and the
    reason. `details` is never logged: it may hold personal data.
    """

    async def record_action(self, session: AsyncSession, entry: AuditActionInput) -> UUID:
        entry_id = uuid4()
        logger.info(
            "interim_audit_action entry_id=%s action=%s module=%s object_type=%s object_id=%s "
            "case_id=%s rule_code=%s reason=%r %s",
            entry_id,
            entry.action,
            entry.module,
            entry.object_type,
            entry.object_id,
            entry.case_id,
            entry.rule_code,
            entry.reason,
            _actor_fields(entry.actor),
        )
        return entry_id

    async def record_access(self, session: AsyncSession, entry: AuditAccessInput) -> UUID:
        entry_id = uuid4()
        logger.info(
            "interim_audit_access entry_id=%s access_kind=%s object_type=%s object_id=%s "
            "case_id=%s reason=%r %s",
            entry_id,
            entry.access_kind,
            entry.object_type,
            entry.object_id,
            entry.case_id,
            entry.reason,
            _actor_fields(entry.actor),
        )
        return entry_id


def _actor_fields(actor: AuditActor) -> str:
    return (
        f"actor_kind={actor.actor_kind} actor_id={actor.actor_id} "
        f"actor_role={actor.actor_role} session_id={actor.session_id} "
        f"is_emergency={actor.is_emergency}"
    )
