from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.common.contracts.event_facts import EventRefValue
from app.modules.chats.domain.enums import ChatMemberRole, ChatState, ChatWriteBlockReason


@dataclass(frozen=True)
class PublishedEvent:
    """The fields of `events.event.published` v2 the chat needs."""

    event_id: UUID  # the meetup id, never the envelope `outbox_id`
    organizer_id: UUID
    end_at: datetime
    published_at: datetime
    is_resume: bool


class ChatPublishOutcome(StrEnum):
    CREATED = "created"
    RESUMED = "resumed"
    UNCHANGED = "unchanged"


@dataclass(frozen=True)
class ChatComposerDto:
    can_write: bool
    block_reason: ChatWriteBlockReason | None
    max_length: int


@dataclass(frozen=True)
class ChatViewDto:
    """The chat as seen by one member (chats.yaml `ChatResponse`)."""

    chat_id: UUID
    event: EventRefValue
    state: ChatState
    read_only_at: datetime
    my_role: ChatMemberRole
    composer: ChatComposerDto
    organizer_blocked: bool
    unread_count: int
    last_read_message_id: UUID | None
