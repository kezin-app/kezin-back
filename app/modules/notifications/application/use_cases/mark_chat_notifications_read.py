from uuid import UUID

from app.common.clock import Clock
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository


class MarkChatNotificationsReadUseCase:
    """`chats.read_marker.moved` -> the user's unread N9 items of that chat are read (Decision
    D-20: reading a chat marks its unread N9 items read). Other chats, other types and other
    users are untouched; a repeated delivery marks nothing more."""

    def __init__(self, notifications: NotificationRepository, clock: Clock) -> None:
        self._notifications = notifications
        self._clock = clock

    async def execute(self, *, user_id: UUID, chat_id: UUID) -> int:
        return await self._notifications.mark_chat_read(user_id, chat_id, now=self._clock())
