from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.chats.application.dto import ChatStateRealtime
from app.modules.chats.application.operations.queue_chat_state_frames_operation import (
    queue_chat_state_frames,
)
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.rules.chat_state import change_end


class UpdateChatEndUseCase:
    """`events.event.changed` with a new `end_at` → recompute `event_end_at` and `read_only_at`;
    a chat closed for time opens again when the new `read_only_at` is in the future (BRQ-09 R3;
    chats.md §3; AD-16 T4). Writes: the chat row only, under its lock; after the commit,
    `chat_state_changed` to the members (Decision D-CHT-61)."""

    def __init__(
        self,
        chats: ChatRepository,
        *,
        clock: Clock = utc_now,
        state_frames: ChatStateRealtime | None = None,
    ) -> None:
        self._chats = chats
        self._clock = clock
        self._state_frames = state_frames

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
        await queue_chat_state_frames(chat, changed, self._state_frames)
        return True
