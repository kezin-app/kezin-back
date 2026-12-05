from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.localization.service import translate
from app.common.pagination.schemas import PaginationMeta
from app.common.responses.error_response import ErrorDetails
from app.common.responses.event_ref import EventRef
from app.common.responses.person_ref import PersonRef
from app.modules.chats.application.dto import (
    ChatMessageDto,
    ChatMessagePageDto,
    ChatRemovedMessageDto,
    ChatSystemMessageDto,
    ChatUserMessageDto,
    ChatViewDto,
    ReadMarkerDto,
)
from app.modules.chats.domain.enums import ChatMemberRole, ChatWriteBlockReason, SystemEvent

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

    @classmethod
    def from_dto(cls, dto: ChatUserMessageDto) -> ChatUserMessage:
        return cls(
            kind="user",
            message_id=dto.message_id,
            chat_id=dto.chat_id,
            author=PersonRef.from_value(dto.author),
            author_is_organizer=dto.author_is_organizer,
            is_own=dto.is_own,
            text=dto.text,
            contains_link=dto.contains_link,
            created_at=dto.created_at,
        )


class ChatRemovedMessage(BaseModel):
    """A message removed by a moderator; the text is never returned. Trace BRQ-09 A11, 4.6."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["removed_by_moderator"]
    message_id: UUID
    chat_id: UUID
    author: PersonRef
    is_own: bool
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: ChatRemovedMessageDto) -> ChatRemovedMessage:
        return cls(
            kind="removed_by_moderator",
            message_id=dto.message_id,
            chat_id=dto.chat_id,
            author=PersonRef.from_value(dto.author),
            is_own=dto.is_own,
            created_at=dto.created_at,
        )


class ChatSystemMessage(BaseModel):
    """A server-posted line such as "Event cancelled", localized for Accept-Language. Trace
    BRQ-09 A3."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["system"]
    message_id: UUID
    chat_id: UUID
    system_event: SystemEvent
    text: str
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: ChatSystemMessageDto) -> ChatSystemMessage:
        return cls(
            kind="system",
            message_id=dto.message_id,
            chat_id=dto.chat_id,
            system_event=dto.system_event,
            text=translate(f"chat_system_{dto.system_event.value}"),
            created_at=dto.created_at,
        )


ChatMessage = Annotated[
    ChatUserMessage | ChatRemovedMessage | ChatSystemMessage, Field(discriminator="kind")
]


def chat_message_from_dto(
    dto: ChatMessageDto,
) -> ChatUserMessage | ChatRemovedMessage | ChatSystemMessage:
    match dto:
        case ChatUserMessageDto():
            return ChatUserMessage.from_dto(dto)
        case ChatRemovedMessageDto():
            return ChatRemovedMessage.from_dto(dto)
        case ChatSystemMessageDto():
            return ChatSystemMessage.from_dto(dto)


class ChatMessagePageResponse(BaseModel):
    """One page of chat history. Trace BRQ-09 S1 step 4."""

    model_config = ConfigDict(extra="forbid")

    items: list[ChatMessage]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: ChatMessagePageDto) -> ChatMessagePageResponse:
        return cls(
            items=[chat_message_from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class ChatSendMessageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_message_id: UUID
    message: ChatUserMessage


class ChatReadMarkerUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    last_read_message_id: UUID = Field(..., description="Latest message the client has shown.")


class ChatReadMarkerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chat_id: UUID
    last_read_message_id: UUID
    unread_count: int = Field(..., ge=0)

    @classmethod
    def from_dto(cls, marker: ReadMarkerDto) -> ChatReadMarkerResponse:
        return cls(
            chat_id=marker.chat_id,
            last_read_message_id=marker.last_read_message_id,
            unread_count=marker.unread_count,
        )


# ---------- WebSocket frames of /v1/chats/ws (chats.yaml `ChatSocket*Frame`) ----------


class ChatSocketSubscribeFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["subscribe"]
    request_id: UUID
    chat_id: UUID


class ChatSocketUnsubscribeFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["unsubscribe"]
    request_id: UUID
    chat_id: UUID


class ChatSocketSendMessageFrame(BaseModel):
    """Same rules as chats_send_message. Trace BRQ-09 S1, A5, A6."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["send_message"]
    request_id: UUID
    chat_id: UUID
    client_message_id: UUID
    text: str = Field(..., min_length=1, max_length=2000)


class ChatSocketMarkReadFrame(BaseModel):
    """Same rules as chats_update_read_marker."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["mark_read"]
    request_id: UUID
    chat_id: UUID
    last_read_message_id: UUID


class ChatSocketPingFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["ping"]


ChatSocketClientFrame = Annotated[
    ChatSocketSubscribeFrame
    | ChatSocketUnsubscribeFrame
    | ChatSocketSendMessageFrame
    | ChatSocketMarkReadFrame
    | ChatSocketPingFrame,
    Field(discriminator="type"),
]


class ChatSocketReadyFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["ready"] = "ready"
    user_id: UUID
    server_time: datetime


class ChatSocketSubscribedFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["subscribed"] = "subscribed"
    request_id: UUID
    chat: ChatResponse


class ChatSocketMessageAckFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["message_ack"] = "message_ack"
    request_id: UUID
    client_message_id: UUID
    message: ChatUserMessage


class ChatSocketReadMarkerUpdatedFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["read_marker_updated"] = "read_marker_updated"
    request_id: UUID
    marker: ChatReadMarkerResponse


class ChatSocketPongFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["pong"] = "pong"
    server_time: datetime


class ChatSocketErrorFrame(BaseModel):
    """A client frame failed; message and details mirror ErrorResponse."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["error"] = "error"
    request_id: UUID | None
    message: str
    details: ErrorDetails
