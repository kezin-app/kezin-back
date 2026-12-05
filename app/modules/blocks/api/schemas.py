from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.pagination.schemas import PaginationMeta
from app.common.responses.person_ref import PersonRef
from app.modules.blocks.application.dto import (
    AdminBlockItemDto,
    AdminBlockPageDto,
    BlockEntryDto,
    BlockEntryPageDto,
)

# Contract schemas of blocks.yaml and blocks.admin.yaml; class names match the component names.


class BlockCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID = Field(..., description="The user to block.")


class BlockResponse(BaseModel):
    """The block just applied; BlockConfirmation `Status=Blocked` shows the avatar and name."""

    model_config = ConfigDict(extra="forbid")

    blocked_user: PersonRef
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: BlockEntryDto) -> BlockResponse:
        return cls(
            blocked_user=PersonRef.from_value(dto.blocked_user), created_at=dto.block.created_at
        )


class BlockEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    blocked_user: PersonRef
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: BlockEntryDto) -> BlockEntry:
        return cls(
            blocked_user=PersonRef.from_value(dto.blocked_user), created_at=dto.block.created_at
        )


class BlockEntryPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[BlockEntry]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: BlockEntryPageDto) -> BlockEntryPageResponse:
        return cls(
            items=[BlockEntry.from_dto(item) for item in dto.items], pagination=dto.pagination
        )


class AdminBlockItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    blocker: PersonRef
    blocked: PersonRef
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminBlockItemDto) -> AdminBlockItem:
        return cls(
            blocker=PersonRef.from_value(dto.blocker),
            blocked=PersonRef.from_value(dto.blocked),
            created_at=dto.block.created_at,
        )


class AdminBlockPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminBlockItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: AdminBlockPageDto) -> AdminBlockPageResponse:
        return cls(
            items=[AdminBlockItem.from_dto(item) for item in dto.items], pagination=dto.pagination
        )
