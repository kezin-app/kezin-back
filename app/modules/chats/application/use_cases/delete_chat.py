from datetime import datetime
from uuid import UUID

from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.rules.chat_state import delete


class DeleteChatUseCase:
    """End of event data retention (the reserved purge event) → state `deleted`; messages and
    read markers are deleted (BRQ-09 4.6, R3). The chat row stays, so a later
    `events.event.published` never creates the chat again. The purge event is reserved and not
    emitted in the MVP (Q-CHATS-6).

    Writes: the chat row (locked first), then the markers and the messages.
    """

    def __init__(self, chats: ChatRepository) -> None:
        self._chats = chats

    async def execute(self, event_id: UUID, purged_at: datetime) -> bool:
        await self._chats.lock_event(event_id)
        chat = await self._chats.get_by_event(event_id, for_update=True)
        if chat is None:
            return False
        deleted = delete(chat, purged_at)
        if deleted is None:
            return False
        await self._chats.update_lifecycle(deleted)
        await self._chats.delete_content(chat.id)
        return True
