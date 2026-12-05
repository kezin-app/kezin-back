from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventRefValue
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonRefValue
from app.common.pagination.schemas import PaginationMeta
from app.modules.chats.domain.entities import Chat
from app.modules.chats.domain.enums import (
    ChatMemberRole,
    ChatState,
    ChatWriteBlockReason,
    SystemEvent,
)
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore
from app.modules.chats.domain.rules.message_moderation import MessageModerationKind

AfterCommit = Callable[[Callable[[], Awaitable[None]]], None]


@dataclass(frozen=True)
class ChatStateRealtime:
    """What a lifecycle use case needs to push `chat_state_changed` once its transaction has
    committed (story 19-9; Decision D-CHT-61)."""

    chats: ChatRepository
    memberships: EventMembershipReader
    blocks: BlockReader
    realtime: ChatRealtimeStore
    after_commit: AfterCommit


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


@dataclass(frozen=True)
class SendMessageCommand:
    """`chats_send_message`: the `Idempotency-Key` is the message's `client_message_id`."""

    chat_id: UUID
    client_message_id: UUID
    text: str


@dataclass(frozen=True)
class ChatUserMessageDto:
    """A visible text message as seen by one member (chats.yaml `ChatUserMessage`)."""

    message_id: UUID
    chat_id: UUID
    author: PersonRefValue
    author_is_organizer: bool
    is_own: bool
    text: str
    contains_link: bool
    created_at: datetime


@dataclass(frozen=True)
class UpdateReadMarkerCommand:
    """`chats_update_read_marker` and the socket `mark_read` frame; `request_id` is the frame's
    correlation id, None over REST."""

    chat_id: UUID
    last_read_message_id: UUID
    request_id: UUID | None = None


@dataclass(frozen=True)
class ReadMarkerDto:
    """chats.yaml `ChatReadMarkerResponse`: the stored marker and the chat's unread count."""

    chat_id: UUID
    last_read_message_id: UUID
    unread_count: int


@dataclass(frozen=True)
class ChatRemovedMessageDto:
    """A message removed by a moderator, without its text (chats.yaml `ChatRemovedMessage`)."""

    message_id: UUID
    chat_id: UUID
    author: PersonRefValue
    is_own: bool
    created_at: datetime


@dataclass(frozen=True)
class ChatSystemMessageDto:
    """A server-posted line; the API boundary localizes its text (chats.yaml
    `ChatSystemMessage`)."""

    message_id: UUID
    chat_id: UUID
    system_event: SystemEvent
    created_at: datetime


ChatMessageDto = ChatUserMessageDto | ChatRemovedMessageDto | ChatSystemMessageDto


@dataclass(frozen=True)
class ChatMessagePageDto:
    """One page of chat history (chats.yaml `ChatMessagePageResponse`)."""

    items: tuple[ChatMessageDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True)
class ClosedChatDto:
    """A chat the closing job made read-only, with its members at that time (Organizer and going
    participants), who are told after the commit (story 19-7)."""

    chat: Chat
    member_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class SocketLimits:
    """Socket settings (chats.md §2, §10; Decision D-19): sockets per user and the idle close."""

    max_sockets_per_user: int
    idle_close: timedelta


@dataclass(frozen=True)
class OpenedSocketDto:
    """An accepted chat socket: its user and when its access token expires (4401 then)."""

    user_id: UUID
    expires_at: datetime


@dataclass(frozen=True)
class MessageModerationCommand:
    """One `reports.moderation_action.applied` or, with `restores`, `.reverted` on a message;
    `action` is then the reverted action. `at` is the action's `occurred_at`."""

    action_id: UUID
    message_id: UUID
    action: MessageModerationKind
    restores: bool
    case_id: UUID | None
    at: datetime
