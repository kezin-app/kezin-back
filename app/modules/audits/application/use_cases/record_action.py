import logging
from collections.abc import Callable
from uuid import UUID, uuid7

from app.common.clock import Clock, utc_now
from app.common.contracts.audit import AuditActionInput
from app.common.events.outbox import EventOutbox
from app.modules.audits.domain.entities import ActionEntryFields
from app.modules.audits.domain.events import emergency_action_recorded_event
from app.modules.audits.domain.interfaces.repositories import AuditActionRepository
from app.modules.audits.domain.rules.entry_actor import assert_action_actor
from app.modules.audits.domain.rules.entry_details import prepare_details
from app.modules.audits.domain.rules.entry_hash import compute_entry_hash

logger = logging.getLogger(__name__)


class RecordActionUseCase:
    """`AuditService.record_action` (`app/common/contracts/audit.py`): works in the caller's
    transaction and never commits.

    Write order: the chain's advisory lock first, then the clock read (so `occurred_at` never
    runs against `seq`), then the read of the latest entry hash, then the insert, then, for an emergency session, the outbox event. The lock is held until the
    caller commits or rolls back, so entries of concurrent callers form one chain; a rollback
    leaves no entry and no event (a gap in `seq` is allowed). The clock is read once.
    """

    def __init__(
        self,
        repository: AuditActionRepository,
        outbox: EventOutbox,
        request_id: Callable[[], str | None],
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._outbox = outbox
        self._request_id = request_id
        self._clock = clock

    async def execute(self, entry: AuditActionInput) -> UUID:
        assert_action_actor(entry.actor)
        prepared = prepare_details(entry.details)
        if prepared.masked_phone_count:
            logger.error(
                "audit_details_phone_masked action=%s masked_count=%d",
                entry.action,
                prepared.masked_phone_count,
            )
        await self._repository.lock_chain()
        fields = ActionEntryFields(
            id=uuid7(),
            occurred_at=self._clock(),
            actor_kind=entry.actor.actor_kind,
            actor_id=entry.actor.actor_id,
            actor_role=entry.actor.actor_role,
            session_id=entry.actor.session_id,
            is_emergency=entry.actor.is_emergency,
            action=entry.action,
            module=entry.module,
            object_type=entry.object_type,
            object_id=entry.object_id,
            case_id=entry.case_id,
            rule_code=entry.rule_code,
            reason=entry.reason,
            evidence_ref=entry.evidence_ref,
            authority_order_ref=entry.authority_order_ref,
            details=prepared.details,
            request_id=self._request_id(),
        )
        prev_hash = await self._repository.latest_entry_hash()
        await self._repository.add(
            fields, prev_hash=prev_hash, entry_hash=compute_entry_hash(prev_hash, fields)
        )
        if fields.is_emergency:
            await self._outbox.emit(emergency_action_recorded_event(fields))
        return fields.id
