from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.chats.domain.enums import ChatState


@dataclass(frozen=True)
class Chat:
    """The chat of one event (chats.md §2 `chats`)."""

    id: UUID
    event_id: UUID
    organizer_id: UUID
    state: ChatState
    event_end_at: datetime
    cancelled_at: datetime | None
    read_only_at: datetime
    frozen_at: datetime | None
    read_only_since: datetime | None
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ChatReadMarker:
    """The last message a member has read (chats.md §2 `chat_read_markers`)."""

    chat_id: UUID
    user_id: UUID
    last_read_message_id: UUID
    last_read_created_at: datetime
    updated_at: datetime
