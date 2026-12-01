from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID


@dataclass(frozen=True)
class ActionEntryFields:
    """The columns of an action entry that the hash covers: everything but the chain order
    (`seq`, assigned by the database) and the two hashes."""

    id: UUID
    occurred_at: datetime
    actor_kind: str
    actor_id: UUID | None
    actor_role: str | None
    session_id: UUID | None
    is_emergency: bool
    action: str
    module: str
    object_type: str
    object_id: UUID | None
    case_id: UUID | None
    rule_code: str | None
    reason: str | None
    evidence_ref: str | None
    authority_order_ref: str | None
    details: dict[str, Any]
    request_id: str | None


@dataclass(frozen=True)
class AccessEntryFields:
    id: UUID
    occurred_at: datetime
    actor_id: UUID
    actor_role: str
    is_emergency: bool
    access_kind: str
    object_type: str
    object_id: UUID | None
    reason: str | None
    case_id: UUID | None
    details: dict[str, Any]
    purge_after: date


@dataclass(frozen=True)
class StoredActionEntry:
    """An action entry as read back for verification: the hashed fields, the chain order and
    the two stored hashes."""

    fields: ActionEntryFields
    seq: int
    prev_hash: str | None
    entry_hash: str
