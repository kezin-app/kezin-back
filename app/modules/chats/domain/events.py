"""Events chats emits through the platform outbox (`_events.md`); registered in
`app/core/dependencies.py`. The builders arrive with the stories that emit each event.

The names notifications consumes stay in `app/common/contracts/chats_events.py`, where consumers
import them; this module declares every chats event.
"""

from typing import Final

from app.common.contracts.chats_events import (
    MESSAGE_SENT,
    MESSAGE_SENT_VERSION,
    READ_MARKER_MOVED,
    READ_MARKER_MOVED_VERSION,
)
from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.chats.domain.entities import Chat

CHAT_CREATED: Final = "chats.chat.created"
CHAT_CREATED_VERSION: Final = 1

CHATS_EVENTS: Final = (
    EventDefinition(CHAT_CREATED, CHAT_CREATED_VERSION),
    EventDefinition(MESSAGE_SENT, MESSAGE_SENT_VERSION),
    EventDefinition(READ_MARKER_MOVED, READ_MARKER_MOVED_VERSION),
)


def chat_created_event(chat: Chat) -> DomainEvent:
    """`chats.chat.created` v1 (informational): the chat of a published event was created."""
    return DomainEvent(
        name=CHAT_CREATED,
        version=CHAT_CREATED_VERSION,
        aggregate_id=chat.id,
        payload={"chat_id": chat.id, "event_id": chat.event_id, "created_at": chat.created_at},
    )
