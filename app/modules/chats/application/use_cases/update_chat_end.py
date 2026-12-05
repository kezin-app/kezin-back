from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.rules.chat_state import change_end


class UpdateChatEndUseCase:
    """`events.event.changed` with a new `end_at` → recompute `event_end_at` and `read_only_at`;
    a chat closed for time opens again when the new `read_only_at` is in the future (BRQ-09 R3;
    chats.md §3; AD-16 T4). Writes: the chat row only, under its lock."""

    def __init__(self, chats: ChatRepository, *, clock: Clock = utc_now) -> None:
        self._chats = chats
        self._clock = clock

    async def execute(self, event_id: UUID, event_end_at: datetime) -> bool:
        await self._chats.lock_event(event_id)
        now = self._clock()
        chat = await self._chats.get_by_event(event_id, for_update=True)
        if chat is None:
            return False
        changed = change_end(chat, event_end_at, now)
        if changed is None:
            return False
        await self._chats.update_lifecycle(changed)
        return True
