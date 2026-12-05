import logging
from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.chats.application.operations.apply_cancellation_operation import (
    apply_cancellation,
)
from app.modules.chats.domain.interfaces.repositories import ChatRepository

logger = logging.getLogger(__name__)


class CancelChatUseCase:
    """`events.event.cancelled` → the `event_cancelled` system message and
    `read_only_at = cancelled_at + 48 h` (BRQ-09 A3; AD-16 T8).

    Writes: the chat row (locked first), then the message. An event cancelled before it was ever
    published has no chat; a cancellation delivered before the chat exists is applied when the
    chat is created (`CreateOrResumeChatUseCase`).
    """

    def __init__(self, chats: ChatRepository, *, clock: Clock = utc_now) -> None:
        self._chats = chats
        self._clock = clock

    async def execute(self, event_id: UUID, cancelled_at: datetime) -> bool:
        await self._chats.lock_event(event_id)
        now = self._clock()
        chat = await self._chats.get_by_event(event_id, for_update=True)
        if chat is None:
            logger.info("chat_cancel_skipped reason=no_chat event_id=%s", event_id)
            return False
        return await apply_cancellation(self._chats, chat, cancelled_at, now) is not None
