from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.responses.event_ref import EventRef
from app.common.responses.person_ref import PersonRef
from app.modules.chats.application.dto import ChatViewDto
from app.modules.chats.domain.enums import ChatMemberRole, ChatWriteBlockReason

# Contract schemas of chats.yaml; class names match the component names.


class ChatComposer(BaseModel):
    """Composer availability for the caller. Trace BRQ-09 A5, A7, R3, AC5."""

    model_config = ConfigDict(extra="forbid")

    can_write: bool
    block_reason: ChatWriteBlockReason | None
    max_length: Literal[2000]


class ChatResponse(BaseModel):
    """The event chat as seen by one member. Trace BRQ-09 S1, A3, A7, A10, R3, R8."""

    model_config = ConfigDict(extra="forbid")

    chat_id: UUID
    event: EventRef
    state: Literal["open", "read_only"]
    read_only_at: datetime
    my_role: ChatMemberRole
    composer: ChatComposer
    organizer_blocked: bool
    unread_count: int = Field(
        ..., ge=0, description="Unread messages of this chat for the caller (R8)."
    )
    last_read_message_id: UUID | None

    @classmethod
    def from_dto(cls, dto: ChatViewDto) -> ChatResponse:
        return cls(
            chat_id=dto.chat_id,
            event=EventRef.from_value(dto.event),
            state=dto.state.value,  # type: ignore[arg-type]
            read_only_at=dto.read_only_at,
            my_role=dto.my_role,
            composer=ChatComposer(
                can_write=dto.composer.can_write,
                block_reason=dto.composer.block_reason,
                max_length=2000,
            ),
            organizer_blocked=dto.organizer_blocked,
            unread_count=dto.unread_count,
            last_read_message_id=dto.last_read_message_id,
        )


class ChatSendMessageRequest(BaseModel):
    """The idempotency key travels in the Idempotency-Key header. Trace BRQ-09 S1, A4, A5."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="Trimmed by the server; blank after trimming → CHAT_MESSAGE_INVALID_LENGTH.",
    )


class ChatUserMessage(BaseModel):
    """A visible text message. Trace BRQ-09 S1, A11, R2, 4.7; MessageBubble."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["user"]
    message_id: UUID
    chat_id: UUID
    author: PersonRef
    author_is_organizer: bool
    is_own: bool
    text: str = Field(..., min_length=1, max_length=2000)
    contains_link: bool
    created_at: datetime


class ChatSendMessageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_message_id: UUID
    message: ChatUserMessage
