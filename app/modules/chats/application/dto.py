from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.common.contracts.event_facts import EventRefValue
from app.modules.chats.domain.enums import ChatMemberRole, ChatState, ChatWriteBlockReason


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
