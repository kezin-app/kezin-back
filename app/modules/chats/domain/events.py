"""Events chats emits through the platform outbox (`_events.md`); registered in
`app/core/dependencies.py`. The builders arrive with the stories that emit each event.

The names notifications consumes stay in `app/common/contracts/chats_events.py`, where consumers
import them; this module declares every chats event.
"""

from collections.abc import Collection
from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.contracts.chats_events import (
    MESSAGE_SENT,
    MESSAGE_SENT_VERSION,
    READ_MARKER_MOVED,
    READ_MARKER_MOVED_VERSION,
)
from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.chats.domain.entities import Chat, ChatMessage, ChatReadMarker

CHAT_CREATED: Final = "chats.chat.created"
CHAT_CREATED_VERSION: Final = 1
CHAT_READ_ONLY: Final = "chats.chat.read_only"
CHAT_READ_ONLY_VERSION: Final = 1
MESSAGE_REMOVED: Final = "chats.message.removed"
MESSAGE_REMOVED_VERSION: Final = 1

CHATS_EVENTS: Final = (
    EventDefinition(CHAT_CREATED, CHAT_CREATED_VERSION),
    EventDefinition(MESSAGE_SENT, MESSAGE_SENT_VERSION),
    EventDefinition(READ_MARKER_MOVED, READ_MARKER_MOVED_VERSION),
    EventDefinition(CHAT_READ_ONLY, CHAT_READ_ONLY_VERSION),
    EventDefinition(MESSAGE_REMOVED, MESSAGE_REMOVED_VERSION),
)


def chat_created_event(chat: Chat) -> DomainEvent:
    """`chats.chat.created` v1 (informational): the chat of a published event was created."""
    return DomainEvent(
        name=CHAT_CREATED,
        version=CHAT_CREATED_VERSION,
        aggregate_id=chat.id,
        payload={"chat_id": chat.id, "event_id": chat.event_id, "created_at": chat.created_at},
    )


def message_sent_event(
    message: ChatMessage,
    *,
    event_id: UUID,
    author_id: UUID,
    preview: str,
    offline_recipient_ids: Collection[UUID],
) -> DomainEvent:
    """`chats.message.sent` v1 (consumer notifications, N9): written in the send transaction with
    the offline members read from presence (adversary F13; BRQ-09 AC1). No author name and a
    preview of at most 60 characters (Q-CHATS-5)."""
    return DomainEvent(
        name=MESSAGE_SENT,
        version=MESSAGE_SENT_VERSION,
        aggregate_id=message.id,
        payload={
            "message_id": message.id,
            "chat_id": message.chat_id,
            "event_id": event_id,
            "author_id": author_id,
            "preview": preview,
            "offline_recipient_ids": sorted(offline_recipient_ids),
            "created_at": message.created_at,
        },
    )


def read_marker_moved_event(
    marker: ChatReadMarker, *, event_id: UUID, unread_count: int
) -> DomainEvent:
    """`chats.read_marker.moved` v1 (consumer notifications: marks the user's N9 items of the
    chat read, D-20). Emitted only when the marker moved forward. The aggregate is the chat, so
    the moves of one user in one chat are delivered in order (Decision D-CHT-27)."""
    return DomainEvent(
        name=READ_MARKER_MOVED,
        version=READ_MARKER_MOVED_VERSION,
        aggregate_id=marker.chat_id,
        payload={
            "chat_id": marker.chat_id,
            "event_id": event_id,
            "user_id": marker.user_id,
            "last_read_message_id": marker.last_read_message_id,
            "unread_count": unread_count,
        },
    )


def chat_read_only_event(chat: Chat) -> DomainEvent:
    """`chats.chat.read_only` v1 (informational): the closing job made the chat read-only
    (BRQ-09 R3, A3)."""
    return DomainEvent(
        name=CHAT_READ_ONLY,
        version=CHAT_READ_ONLY_VERSION,
        aggregate_id=chat.id,
        payload={
            "chat_id": chat.id,
            "event_id": chat.event_id,
            "read_only_at": chat.read_only_at,
        },
    )


def message_removed_event(
    message: ChatMessage,
    *,
    event_id: UUID,
    case_id: UUID | None,
    visibility: str,
    at: datetime,
) -> DomainEvent:
    """`chats.message.removed` v1 (informational; audit entries come from reports): a message was
    hidden at triage or removed by a moderator. One per applied action, keyed by the message."""
    return DomainEvent(
        name=MESSAGE_REMOVED,
        version=MESSAGE_REMOVED_VERSION,
        aggregate_id=message.id,
        payload={
            "message_id": message.id,
            "chat_id": message.chat_id,
            "event_id": event_id,
            "author_id": message.author_id,
            "case_id": case_id,
            "visibility": visibility,
            "at": at,
        },
    )
