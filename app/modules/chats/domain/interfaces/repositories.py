from collections.abc import Collection
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.chats.domain.entities import Chat, ChatReadMarker


class ChatRepository(Protocol):
    async def get_chat(self, chat_id: UUID) -> Chat | None:
        """The chat with this id in any state, deleted included."""
        ...

    async def get_chat_by_event(self, event_id: UUID) -> Chat | None:
        """The chat of this event in any state, deleted included."""
        ...

    async def get_read_marker(self, chat_id: UUID, user_id: UUID) -> ChatReadMarker | None: ...

    async def count_unread_messages(
        self,
        chat_id: UUID,
        user_id: UUID,
        after: datetime | None,
        excluded_author_ids: Collection[UUID],
    ) -> int:
        """Messages of the chat with `kind = user`, `status = sent`, another author not in
        `excluded_author_ids`, created strictly after `after` (all of them when `None`)."""
        ...
