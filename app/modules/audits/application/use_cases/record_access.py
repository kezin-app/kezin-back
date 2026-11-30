import logging
from uuid import UUID, uuid7

from app.common.clock import Clock, utc_now
from app.common.contracts.audit import AuditAccessInput
from app.modules.audits.domain.entities import AccessEntryFields
from app.modules.audits.domain.interfaces.repositories import AuditAccessRepository
from app.modules.audits.domain.rules.entry_actor import require_access_actor
from app.modules.audits.domain.rules.entry_details import prepare_details
from app.modules.audits.domain.rules.retention import purge_after

logger = logging.getLogger(__name__)


class RecordAccessUseCase:
    """`AuditService.record_access` (`app/common/contracts/audit.py`): works in the caller's
    transaction and never commits.

    One insert, no locks; a rollback leaves no entry. `purge_after` is the Almaty day of the
    entry plus 12 months. The clock is read once.
    """

    def __init__(self, repository: AuditAccessRepository, *, clock: Clock = utc_now) -> None:
        self._repository = repository
        self._clock = clock

    async def execute(self, entry: AuditAccessInput) -> UUID:
        occurred_at = self._clock()
        actor_id, actor_role = require_access_actor(entry.actor)
        prepared = prepare_details(entry.details)
        if prepared.masked_phone_count:
            logger.error(
                "audit_details_phone_masked access_kind=%s masked_count=%d",
                entry.access_kind,
                prepared.masked_phone_count,
            )
        fields = AccessEntryFields(
            id=uuid7(),
            occurred_at=occurred_at,
            actor_id=actor_id,
            actor_role=actor_role,
            is_emergency=entry.actor.is_emergency,
            access_kind=entry.access_kind,
            object_type=entry.object_type,
            object_id=entry.object_id,
            reason=entry.reason,
            case_id=entry.case_id,
            details=prepared.details,
            purge_after=purge_after(occurred_at),
        )
        await self._repository.add(fields)
        return fields.id
