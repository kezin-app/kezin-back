from collections.abc import Mapping
from uuid import UUID

from app.common.contracts.people import PersonRefValue
from app.modules.audits.application.dto import AccessEntryDto, ActionEntryDto
from app.modules.audits.application.mappers.audit_actor_mapper import build_actor
from app.modules.audits.domain.entities import AccessEntryFields, ActionEntryRecord


def action_entry_dto(
    record: ActionEntryRecord, people: Mapping[UUID, PersonRefValue]
) -> ActionEntryDto:
    entry = record.entry
    return ActionEntryDto(
        entry_id=entry.id,
        occurred_at=entry.occurred_at,
        actor=build_actor(
            entry.actor_kind, entry.actor_id, entry.actor_role, entry.is_emergency, people
        ),
        action=entry.action,
        module=entry.module,
        object_type=entry.object_type,
        object_id=entry.object_id,
        case_id=entry.case_id,
        rule_code=entry.rule_code,
        reason=entry.reason,
        evidence_ref=entry.evidence_ref,
        authority_order_ref=entry.authority_order_ref,
        details=entry.details,
        request_id=entry.request_id,
        entry_hash=record.entry_hash,
    )


def access_entry_dto(
    entry: AccessEntryFields, people: Mapping[UUID, PersonRefValue]
) -> AccessEntryDto:
    return AccessEntryDto(
        entry_id=entry.id,
        occurred_at=entry.occurred_at,
        actor=build_actor("staff", entry.actor_id, entry.actor_role, entry.is_emergency, people),
        access_kind=entry.access_kind,
        object_type=entry.object_type,
        object_id=entry.object_id,
        reason=entry.reason,
        case_id=entry.case_id,
        purge_after=entry.purge_after,
    )
