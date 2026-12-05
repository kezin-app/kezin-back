from datetime import datetime
from uuid import uuid4

from app.modules.chats.domain.entities import Chat, ChatMessage
from app.modules.chats.domain.enums import MessageKind, MessageStatus, SystemEvent
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.rules.chat_state import cancel
from app.modules.chats.domain.rules.message_order import next_message_created_at


async def apply_cancellation(
    chats: ChatRepository, chat: Chat, cancelled_at: datetime, now: datetime
) -> Chat | None:
    """Event cancelled (BRQ-09 A3; AD-16 T8): `read_only_at = cancelled_at + 48 h` and one
    `event_cancelled` system message at `max(now, previous + 1 µs)` (Decision D-19). None when
    the chat already knows the cancellation, so a redelivery adds no second message.

    The caller holds the chat row lock (the per-chat lock of D-19) and owns the transaction.
    """
    cancelled = cancel(chat, cancelled_at)
    if cancelled is None:
        return None
    await chats.update_lifecycle(cancelled)
    previous = await chats.get_last_message_created_at(chat.id)
    await chats.add_message(
        ChatMessage(
            id=uuid4(),
            chat_id=chat.id,
            kind=MessageKind.SYSTEM,
            author_id=None,
            system_event=SystemEvent.EVENT_CANCELLED,
            text=None,
            contains_link=False,
            client_message_id=None,
            status=MessageStatus.SENT,
            created_at=next_message_created_at(previous, now),
        )
    )
    return cancelled
