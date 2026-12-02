from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.modules.invitations.application.dto import (
    CreateLinkCommand,
    PrivateLinkDto,
    UpdateLinkCommand,
)
from app.modules.invitations.domain.enums import PrivateLinkStatus

# Contract schemas of invitations.yaml; class names match the component names.


class InvitationPrivateLinkStatus(StrEnum):
    ACTIVE = PrivateLinkStatus.ACTIVE.value
    REVOKED = PrivateLinkStatus.REVOKED.value
    EXPIRED = PrivateLinkStatus.EXPIRED.value
    REPLACED = PrivateLinkStatus.REPLACED.value


class InvitationPrivateLinkResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    private_link_id: UUID
    url: str = Field(..., json_schema_extra={"format": "uri"})
    status: InvitationPrivateLinkStatus
    expires_at: datetime | None
    max_uses: int | None = Field(..., ge=1, le=10000)
    uses_count: int = Field(..., ge=0)
    valid_until: datetime
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: PrivateLinkDto) -> Self:
        return cls(
            private_link_id=dto.private_link_id,
            url=dto.url,
            status=InvitationPrivateLinkStatus(dto.status.value),
            expires_at=dto.expires_at,
            max_uses=dto.max_uses,
            uses_count=dto.uses_count,
            valid_until=dto.valid_until,
            created_at=dto.created_at,
        )


class InvitationPrivateLinkCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expires_at: AwareDatetime | None = None
    max_uses: int | None = Field(default=None, ge=1, le=10000)

    def to_command(self) -> CreateLinkCommand:
        return CreateLinkCommand(expires_at=self.expires_at, max_uses=self.max_uses)


class InvitationPrivateLinkUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expires_at: AwareDatetime | None = None
    max_uses: int | None = Field(default=None, ge=1, le=10000)

    @model_validator(mode="after")
    def _at_least_one_field(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        return self

    def to_command(self) -> UpdateLinkCommand:
        return UpdateLinkCommand(
            expires_at=self.expires_at,
            max_uses=self.max_uses,
            fields=frozenset(self.model_fields_set),
        )
