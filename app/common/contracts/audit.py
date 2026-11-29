"""Audit port. Owner: audits (epic 9). Consumers: every module's `/v1/admin` writes and
access-logged reads (BRQ-13 R6, R7).

Until the audits epic, users binds it to an `INTERIM (epic 13)` adapter that logs a structured
line only.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import StaffRole


@dataclass(frozen=True)
class AuditActor:
    actor_kind: Literal["staff", "system"]
    actor_id: UUID | None
    actor_role: StaffRole | None
    session_id: UUID | None
    is_emergency: bool


@dataclass(frozen=True)
class AuditActionInput:
    actor: AuditActor
    action: str  # "<module>.<object>.<verb>"
    module: str
    object_type: str
    object_id: UUID | None
    case_id: UUID | None = None
    rule_code: str | None = None
    reason: str | None = None
    evidence_ref: str | None = None
    authority_order_ref: str | None = None
    details: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AuditAccessInput:
    actor: AuditActor
    access_kind: Literal[
        "profile_view",
        "case_view",
        "event_view",
        "blocks_view",
        "invitation_file_view",
        "phone_search",
        "data_export",
        "deletion",
        "csv_export",
        "access_log_view",
    ]
    object_type: str
    object_id: UUID | None
    reason: str | None
    case_id: UUID | None = None
    details: Mapping[str, Any] = field(default_factory=dict)


class AuditService(Protocol):
    """Writing port: uses the caller's `AsyncSession` and never commits.

    Raises none of its own (database errors propagate and roll the caller back). Lock order:
    insert only, no row locks. Emits `audits.emergency_action.recorded` when
    `actor.is_emergency`.
    """

    async def record_action(self, session: AsyncSession, entry: AuditActionInput) -> UUID: ...

    async def record_access(self, session: AsyncSession, entry: AuditAccessInput) -> UUID: ...
