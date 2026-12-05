"""When a member's read marker moves (chats.yaml `chats_update_read_marker`; chats.md §2
`chat_read_markers`; BRQ-09 R8, AC11)."""

from app.modules.chats.domain.entities import ChatMessage, ChatReadMarker


def moves_forward(current: ChatReadMarker | None, message: ChatMessage) -> bool:
    """The marker only moves to a later message; the same or an older one leaves it unchanged
    (Decision D-CHT-26)."""
    return current is None or message.created_at > current.last_read_created_at
