import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from app.modules.audits.domain.entities import ActionEntryFields

CHAIN_LOCK_NAME = "audits.action_chain"


def canonical_json(entry: ActionEntryFields) -> str:
    """The row as JSON with sorted keys, UTC timestamps ending in `Z`, lower-case uuids and no
    spaces. It excludes `seq`, `prev_hash` and `entry_hash` (audits-design.md, hash chain)."""
    document: dict[str, Any] = {
        "id": str(entry.id),
        "occurred_at": _timestamp(entry.occurred_at),
        "actor_kind": entry.actor_kind,
        "actor_id": _uuid_text(entry.actor_id),
        "actor_role": entry.actor_role,
        "session_id": _uuid_text(entry.session_id),
        "is_emergency": entry.is_emergency,
        "action": entry.action,
        "module": entry.module,
        "object_type": entry.object_type,
        "object_id": _uuid_text(entry.object_id),
        "case_id": _uuid_text(entry.case_id),
        "rule_code": entry.rule_code,
        "reason": entry.reason,
        "evidence_ref": entry.evidence_ref,
        "authority_order_ref": entry.authority_order_ref,
        "details": entry.details,
        "request_id": entry.request_id,
    }
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_entry_hash(prev_hash: str | None, entry: ActionEntryFields) -> str:
    """SHA-256 over `prev_hash` (empty for the first entry) followed by the canonical JSON."""
    material = (prev_hash or "") + canonical_json(entry)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _uuid_text(value: object) -> str | None:
    return None if value is None else str(value)
