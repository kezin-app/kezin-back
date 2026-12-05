"""Response schemas of `modules/plans.yaml`."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.pagination.schemas import PaginationMeta
from app.common.responses.event_ref import EventRef
from app.common.responses.person_ref import MediaImage
from app.modules.plans.application.dto import (
    PlanBadgeDto,
    PlanChatEntryDto,
    PlanItemDto,
    PlanItemPageDto,
)
from app.modules.plans.domain.enums import (
    PlanItemRole,
    PlanNextAction,
    PlanOrganizerCheckOff,
    PlanParticipationStatus,
)


class PlanChatEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chat_id: UUID
    unread_count: int | None = Field(..., ge=0)
    read_only: bool

    @classmethod
    def from_dto(cls, dto: PlanChatEntryDto) -> PlanChatEntry:
        return cls(chat_id=dto.chat_id, unread_count=dto.unread_count, read_only=dto.read_only)


class PlanItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: EventRef
    cover: MediaImage | None
    place_name: str | None = Field(..., max_length=300)
    role: PlanItemRole
    participation_status: PlanParticipationStatus | None
    waitlist_position: int | None = Field(..., ge=1)
    organizer_check_off: PlanOrganizerCheckOff | None
    next_action: PlanNextAction
    cancellation_reason: str | None
    chat: PlanChatEntry | None

    @classmethod
    def from_dto(cls, dto: PlanItemDto) -> PlanItem:
        return cls(
            event=EventRef.from_value(dto.event),
            cover=None if dto.cover is None else MediaImage.from_value(dto.cover),
            place_name=dto.place_name,
            role=dto.role,
            participation_status=dto.participation_status,
            waitlist_position=dto.waitlist_position,
            organizer_check_off=dto.organizer_check_off,
            next_action=dto.next_action,
            cancellation_reason=dto.cancellation_reason,
            chat=None if dto.chat is None else PlanChatEntry.from_dto(dto.chat),
        )


class PlanItemPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[PlanItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: PlanItemPageDto) -> PlanItemPageResponse:
        return cls(
            items=[PlanItem.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class PlanBadgeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unread_chat_messages: int = Field(..., ge=0)

    @classmethod
    def from_dto(cls, dto: PlanBadgeDto) -> PlanBadgeResponse:
        return cls(unread_chat_messages=dto.unread_chat_messages)
