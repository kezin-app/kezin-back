from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.responses.person_ref import PersonRef
from app.modules.blocks.application.dto import BlockEntryDto

# Contract schemas of blocks.yaml; class names match the component names.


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
