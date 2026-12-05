from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.chats.domain.entities import Chat, ChatMessage, ChatReadMarker


class ChatRepository(Protocol):
    async def lock_event(self, event_id: UUID) -> None:
        """Transaction-scoped lock on the event id, taken first by every lifecycle reaction, so a
        reaction that runs while the chat is being created waits and then sees it."""
        ...

    async def get_by_event(self, event_id: UUID, *, for_update: bool = False) -> Chat | None:
        """The chat of an event; `for_update` takes the per-chat row lock."""
        ...

    async def create(self, chat: Chat) -> bool:
        """Insert the chat. False when the event already has one (UNIQUE `event_id`)."""
        ...

    async def update_lifecycle(self, chat: Chat) -> None:
        """Write the state, times and freeze of the chat."""
        ...

    async def get_last_message_created_at(self, chat_id: UUID) -> datetime | None: ...

    async def add_message(self, message: ChatMessage) -> None: ...

    async def delete_content(self, chat_id: UUID) -> None:
        """Delete the read markers and the messages of the chat; the chat row stays."""
        ...

    async def get_chat(self, chat_id: UUID) -> Chat | None:
        """The chat with this id in any state, deleted included."""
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


class ChatMessageRepository(Protocol):
    """Read side of the chat history (chats_list_messages; BRQ-09 S1 step 4, A11, R4).

    A visible message is any message of the chat except one hidden at triage
    (`hidden_pending_review`) and except user messages of `excluded_author_ids`; system messages
    have no author and are always visible. `before` and `after` are strict bounds on
    `created_at`. The text of a removed message is never read: it comes back as `None`.
    """

    async def list_visible_messages(
        self,
        chat_id: UUID,
        *,
        excluded_author_ids: Collection[UUID],
        before: datetime | None,
        after: datetime | None,
        newest_first: bool,
        offset: int,
        limit: int,
    ) -> Sequence[ChatMessage]: ...

    async def count_visible_messages(
        self,
        chat_id: UUID,
        *,
        excluded_author_ids: Collection[UUID],
        before: datetime | None,
        after: datetime | None,
    ) -> int: ...
