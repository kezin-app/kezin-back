from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationMeta
from app.modules.audits.application.dto import (
    AccessEntriesPageDto,
    AccessEntryDto,
    ActionEntriesPageDto,
    ActionEntryDto,
    AuditActorDto,
)

AccessKind = Literal[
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
ActionCode = Annotated[str, Field(pattern=r"^[a-z_]+\.[a-z_]+\.[a-z_]+$", max_length=80)]
ModuleName = Annotated[str, Field(pattern=r"^[a-z_]+$", max_length=32)]


class AdminAuditActor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor_kind: Literal["staff", "system"]
    user_id: UUID | None
    display_name: str | None = Field(..., max_length=40)
    role: StaffRole | None
    is_emergency: bool

    @classmethod
    def from_dto(cls, dto: AuditActorDto) -> AdminAuditActor:
        return cls(
            actor_kind=dto.actor_kind,  # type: ignore[arg-type]
            user_id=dto.user_id,
            display_name=dto.display_name,
            role=StaffRole(dto.role) if dto.role is not None else None,
            is_emergency=dto.is_emergency,
        )


class AdminAuditActionEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_id: UUID
    occurred_at: datetime
    actor: AdminAuditActor
    action: str = Field(..., max_length=80)
    module: str = Field(..., max_length=32)
    object_type: str = Field(..., max_length=40)
    object_id: UUID | None
    case_id: UUID | None
    rule_code: str | None = Field(..., max_length=3)
    reason: str | None = Field(..., max_length=2000)
    evidence_ref: str | None = Field(..., max_length=500)
    authority_order_ref: str | None = Field(..., max_length=200)
    details: dict[str, Any]
    request_id: str | None = Field(..., max_length=64)
    entry_hash: str = Field(..., pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def from_dto(cls, dto: ActionEntryDto) -> AdminAuditActionEntry:
        return cls(
            entry_id=dto.entry_id,
            occurred_at=dto.occurred_at,
            actor=AdminAuditActor.from_dto(dto.actor),
            action=dto.action,
            module=dto.module,
            object_type=dto.object_type,
            object_id=dto.object_id,
            case_id=dto.case_id,
            rule_code=dto.rule_code,
            reason=dto.reason,
            evidence_ref=dto.evidence_ref,
            authority_order_ref=dto.authority_order_ref,
            details=dto.details,
            request_id=dto.request_id,
            entry_hash=dto.entry_hash,
        )


class AdminAuditActionEntryPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAuditActionEntry]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: ActionEntriesPageDto) -> AdminAuditActionEntryPageResponse:
        return cls(
            items=[AdminAuditActionEntry.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class AdminAuditAccessEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_id: UUID
    occurred_at: datetime
    actor: AdminAuditActor
    access_kind: AccessKind
    object_type: str = Field(..., max_length=40)
    object_id: UUID | None
    reason: str | None = Field(..., max_length=1000)
    case_id: UUID | None
    purge_after: date

    @classmethod
    def from_dto(cls, dto: AccessEntryDto) -> AdminAuditAccessEntry:
        return cls(
            entry_id=dto.entry_id,
            occurred_at=dto.occurred_at,
            actor=AdminAuditActor.from_dto(dto.actor),
            access_kind=dto.access_kind,  # type: ignore[arg-type]
            object_type=dto.object_type,
            object_id=dto.object_id,
            reason=dto.reason,
            case_id=dto.case_id,
            purge_after=dto.purge_after,
        )


class AdminAuditAccessEntryPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAuditAccessEntry]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: AccessEntriesPageDto) -> AdminAuditAccessEntryPageResponse:
        return cls(
            items=[AdminAuditAccessEntry.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )
