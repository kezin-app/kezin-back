from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from app.common.pagination.schemas import PaginationMeta


@dataclass(frozen=True, slots=True)
class AuditActorDto:
    """`AdminAuditActor`: the actor of an entry; `display_name` is null for a system actor, a
    missing person and a deleted account."""

    actor_kind: str
    user_id: UUID | None
    display_name: str | None
    role: str | None
    is_emergency: bool


@dataclass(frozen=True, slots=True)
class ActionEntryDto:
    entry_id: UUID
    occurred_at: datetime
    actor: AuditActorDto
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
    entry_hash: str


@dataclass(frozen=True, slots=True)
class AccessEntryDto:
    entry_id: UUID
    occurred_at: datetime
    actor: AuditActorDto
    access_kind: str
    object_type: str
    object_id: UUID | None
    reason: str | None
    case_id: UUID | None
    purge_after: date


@dataclass(frozen=True, slots=True)
class ActionEntriesPageDto:
    items: list[ActionEntryDto]
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class AccessEntriesPageDto:
    items: list[AccessEntryDto]
    pagination: PaginationMeta
