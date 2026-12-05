"""The `chat_state_changed` server frame of `/v1/chats/ws`, built without I/O."""

from typing import Any

from app.modules.chats.application.mappers.chat_message_mapper import utc_text
from app.modules.chats.domain.entities import Chat
from app.modules.chats.domain.rules.chat_view import served_state


def chat_state_changed_frame(chat: Chat) -> dict[str, Any]:
    """`ChatSocketChatStateChangedFrame`: the chat became read-only or its closing time moved
    (chats.yaml; BRQ-09 R3, A3, AC5)."""
    return {
        "type": "chat_state_changed",
        "chat_id": str(chat.id),
        "state": served_state(chat).value,
        "read_only_at": utc_text(chat.read_only_at),
    }
