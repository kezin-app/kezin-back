"""Chat messages as the staff snapshot shapes of `ChatMessageReader` and `ModerationTargetReader`
(`_ports.md`), built without I/O. The text of a removed message is already `None`."""

from typing import Any

from app.common.contracts.chat_messages import ChatMessageSnapshot, ChatMessageSnapshotItem
from app.modules.chats.domain.entities import ChatMessage
from app.modules.chats.domain.enums import MessageKind


def to_snapshot_item(message: ChatMessage) -> ChatMessageSnapshotItem:
    return ChatMessageSnapshotItem(
        message_id=message.id,
        author_id=message.author_id,
        kind="user" if message.kind == MessageKind.USER else "system",
        text=message.text,
        status=message.status.value,
        created_at=message.created_at,
    )


def snapshot_item_body(item: ChatMessageSnapshotItem) -> dict[str, Any]:
    """One item as JSON for the case snapshot payload."""
    return {
        "message_id": str(item.message_id),
        "author_id": None if item.author_id is None else str(item.author_id),
        "kind": item.kind,
        "text": item.text,
        "status": item.status,
        "created_at": item.created_at.isoformat(),
    }


def thread_snapshot_body(snapshot: ChatMessageSnapshot) -> dict[str, Any]:
    """The `message` target payload: the reported message and the thread around it."""
    return {
        "chat_id": str(snapshot.chat_id),
        "event_id": str(snapshot.event_id),
        "message": snapshot_item_body(snapshot.target),
        "surrounding": [snapshot_item_body(item) for item in snapshot.surrounding],
    }
