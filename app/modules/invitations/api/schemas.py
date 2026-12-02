from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.common.pagination.schemas import PaginationMeta
from app.common.pagination.utils import build_pagination_meta
from app.common.responses.event_ref import EventRef
from app.common.responses.person_ref import PersonRef
from app.modules.invitations.application.dto import (
    CandidatePageDto,
    CreateLinkCommand,
    PrivateLinkDto,
    PrivateLinkOpenDto,
    QuotaDto,
    ReceivedPageDto,
    SendResultDto,
    SharePayloadDto,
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


class InvitationLinkKind(StrEnum):
    PUBLIC = "public"
    PRIVATE = "private"


class InvitationSharePayloadResponse(BaseModel):
    """Share sheet payload (BRQ-07 S1, R1, R4, A1)."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    link_kind: InvitationLinkKind
    has_link: bool = Field(
        ..., description="False for a Private Event without an active private link (A1)."
    )
    url: str | None = Field(..., json_schema_extra={"format": "uri"})
    subject: str = Field(..., max_length=80)
    text: str = Field(..., max_length=1000)
    can_manage_link: bool

    @classmethod
    def from_dto(cls, dto: SharePayloadDto) -> Self:
        return cls(
            event_id=dto.event_id,
            link_kind=InvitationLinkKind(dto.link_kind),
            has_link=dto.has_link,
            url=dto.url,
            subject=dto.subject,
            text=dto.text,
            can_manage_link=dto.can_manage_link,
        )


class InvitationCandidateItem(BaseModel):
    """A person found by display name (BRQ-07 S4 step 1, R8)."""

    model_config = ConfigDict(extra="forbid")

    person: PersonRef
    already_member: bool
    already_invited: bool = Field(
        ..., description="Already invited to this event by the caller (no status beyond that, R9)."
    )


class InvitationCandidatePageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[InvitationCandidateItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: CandidatePageDto) -> Self:
        return cls(
            items=[
                InvitationCandidateItem(
                    person=PersonRef.from_value(item.person),
                    already_member=item.already_member,
                    already_invited=item.already_invited,
                )
                for item in dto.items
            ],
            pagination=build_pagination_meta(
                page=dto.page, limit=dto.limit, total_items=dto.total_items
            ),
        )


class InvitationSendRequest(BaseModel):
    """Invitation batch (BRQ-07 S4 step 1)."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    recipient_user_ids: list[UUID] = Field(..., min_length=1, max_length=30)

    @field_validator("recipient_user_ids")
    @classmethod
    def _unique(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("recipient_user_ids must be unique")
        return value


class InvitationSendResponse(BaseModel):
    """Deliberately carries no per-recipient outcome (A7, R9)."""

    model_config = ConfigDict(extra="forbid")

    remaining_today: int = Field(..., ge=0)
    resets_at: datetime

    @classmethod
    def from_dto(cls, dto: SendResultDto) -> Self:
        return cls(remaining_today=dto.remaining_today, resets_at=dto.resets_at)


class InvitationCooldownSource(StrEnum):
    AUTOMATED = "automated"
    MODERATOR = "moderator"


class InvitationCooldown(BaseModel):
    """The caller's own cooldown, a projection of the reports decision (AD-17)."""

    model_config = ConfigDict(extra="forbid")

    cooldown_id: UUID
    decision_id: UUID = Field(
        ..., description="Decision id in reports; the Appeal action files an appeal on it."
    )
    source: InvitationCooldownSource
    reason: str = Field(..., description="Localized reason; never names reporters (BRQ-10 R7).")
    applied_at: datetime
    until: datetime
    appealable: bool


class InvitationQuotaResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    daily_limit: int = Field(..., ge=1)
    sent_today: int = Field(..., ge=0)
    remaining_today: int = Field(..., ge=0)
    resets_at: datetime
    cooldown: InvitationCooldown | None

    @classmethod
    def from_dto(cls, dto: QuotaDto) -> Self:
        cooldown = dto.cooldown
        return cls(
            daily_limit=dto.daily_limit,
            sent_today=dto.sent_today,
            remaining_today=dto.remaining_today,
            resets_at=dto.resets_at,
            cooldown=None
            if cooldown is None
            else InvitationCooldown(
                cooldown_id=cooldown.cooldown_id,
                decision_id=cooldown.decision_id,
                source=InvitationCooldownSource(cooldown.source),
                reason=cooldown.reason,
                applied_at=cooldown.applied_at,
                until=cooldown.until,
                appealable=cooldown.appealable,
            ),
        )


class InvitationReceivedItem(BaseModel):
    """An active invitation to the caller (BRQ-07 S4 step 2)."""

    model_config = ConfigDict(extra="forbid")

    invitation_id: UUID
    event: EventRef
    sender: PersonRef
    created_at: datetime


class InvitationReceivedPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[InvitationReceivedItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: ReceivedPageDto) -> Self:
        return cls(
            items=[
                InvitationReceivedItem(
                    invitation_id=item.invitation_id,
                    event=EventRef.from_value(item.event),
                    sender=PersonRef.from_value(item.sender),
                    created_at=item.created_at,
                )
                for item in dto.items
            ],
            pagination=build_pagination_meta(
                page=dto.page, limit=dto.limit, total_items=dto.total_items
            ),
        )
