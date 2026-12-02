from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.common.responses.event_ref import EventRef
from app.modules.invitations.application.dto import (
    CreateLinkCommand,
    PrivateLinkDto,
    PrivateLinkOpenDto,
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


class InvitationPrivateLinkPreviewRequest(BaseModel):
    """Token taken from the private link URL."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=16, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class InvitationPrivateLinkRedeemRequest(InvitationPrivateLinkPreviewRequest):
    pass


class InvitationPrivateLinkActivePreview(BaseModel):
    """Guest view of a valid private link. Absent by design: event id, address, coordinates,
    Meeting Point, participants, chat (BRQ-07 R6, AC10)."""

    model_config = ConfigDict(extra="forbid")

    state: Literal["active"]
    title: str = Field(..., min_length=5, max_length=80)
    start_date: date = Field(..., description="Event date in Asia/Almaty (BRQ-07 R6).")
    start_at: datetime
    organizer_display_name: str = Field(..., min_length=1, max_length=40)
    is_private: Literal[True]


class InvitationPrivateLinkCancelledPreview(BaseModel):
    """The "Event cancelled" view: the title only (BRQ-12 A11)."""

    model_config = ConfigDict(extra="forbid")

    state: Literal["cancelled"]
    title: str = Field(..., min_length=5, max_length=80)
    is_private: Literal[True]


class InvitationPrivateLinkAccepted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["accepted"]
    event: EventRef
    already_member: bool


InvitationPrivateLinkPreviewResponse = Annotated[
    InvitationPrivateLinkActivePreview | InvitationPrivateLinkCancelledPreview,
    Field(discriminator="state"),
]
InvitationPrivateLinkRedeemResponse = Annotated[
    InvitationPrivateLinkAccepted | InvitationPrivateLinkCancelledPreview,
    Field(discriminator="state"),
]


def preview_response(
    dto: PrivateLinkOpenDto,
) -> InvitationPrivateLinkActivePreview | InvitationPrivateLinkCancelledPreview:
    if dto.state == "cancelled":
        return InvitationPrivateLinkCancelledPreview(
            state="cancelled", title=dto.title, is_private=True
        )
    assert dto.start_date is not None and dto.start_at is not None  # noqa: S101
    assert dto.organizer_display_name is not None  # noqa: S101
    return InvitationPrivateLinkActivePreview(
        state="active",
        title=dto.title,
        start_date=dto.start_date,
        start_at=dto.start_at,
        organizer_display_name=dto.organizer_display_name,
        is_private=True,
    )


def redeem_response(
    dto: PrivateLinkOpenDto,
) -> InvitationPrivateLinkAccepted | InvitationPrivateLinkCancelledPreview:
    if dto.state == "cancelled" or dto.event is None:
        return InvitationPrivateLinkCancelledPreview(
            state="cancelled", title=dto.title, is_private=True
        )
    return InvitationPrivateLinkAccepted(
        state="accepted", event=EventRef.from_value(dto.event), already_member=dto.already_member
    )
