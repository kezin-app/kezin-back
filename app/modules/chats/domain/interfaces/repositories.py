from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.chats.domain.entities import (
    Chat,
    ChatMessage,
    ChatReadMarker,
    MessageModeration,
)


class ChatRepository(Protocol):
    """Chats, read markers and the write side of messages (send, lifecycle, rate fallback).
    History reads are in `ChatMessageRepository`."""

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

    async def get_chat(self, chat_id: UUID, *, for_update: bool = False) -> Chat | None:
        """The chat with this id in any state, deleted included; `for_update` takes the per-chat
        row lock."""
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

    async def count_unread_by_chat(
        self, user_id: UUID, chat_ids: Collection[UUID], excluded_author_ids: Collection[UUID]
    ) -> Mapping[UUID, int]:
        """`count_unread_messages` for many chats at once, each after the user's own read marker
        (all messages when the user has none). The same formula, one query; a chat with nothing
        unread is absent."""
        ...

    async def move_read_marker(self, marker: ChatReadMarker) -> bool:
        """Store the marker unless the stored one is at the same or a later message
        (`last_read_created_at` only moves forward, chats.md §2). True when it was written."""
        ...

    async def list_chats_by_event_ids(self, event_ids: Collection[UUID]) -> Sequence[Chat]:
        """The chats of these events in any state, deleted included."""
        ...

    async def list_open_chats_with_author_messages(self, author_id: UUID) -> Sequence[Chat]:
        """The `open`, unfrozen chats (the ones that count unread) that hold at least one user
        message of the author with `status = sent`: the only chats whose unread counts a block or
        unblock of that author changes (Decision D-CHT-59)."""
        ...

    async def list_author_message_times_since(
        self, author_id: UUID, since: datetime
    ) -> Sequence[datetime]:
        """`created_at` of the author's user messages in all chats strictly after `since`, oldest
        first (`ix_chat_messages_author_created`; the rate-limit fallback, D-CHT-4)."""
        ...

    async def close_due_chats(self, now: datetime, *, limit: int) -> Sequence[Chat]:
        """Set `state = read_only` and `read_only_since = now` on at most `limit` `open` chats
        whose `read_only_at <= now`, oldest `read_only_at` first, and return them as written.
        One statement re-reads each row as it locks it, so a chat whose `read_only_at` moved
        later is skipped, and a chat locked by another transaction is left for the next run
        (Decision D-CHT-30)."""
        ...

    async def delete_read_markers_of_user(self, user_id: UUID) -> int:
        """Delete every read marker of the user in all chats; the number deleted (erasure,
        chats.md §2; Decision D-CHT-50)."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class ChatMessageRepository(Protocol):
    """Read side of the chat history (chats_list_messages; BRQ-09 S1 step 4, A11, R4); messages
    are written through `ChatRepository`.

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

    async def get_visible_message(
        self, chat_id: UUID, message_id: UUID, *, excluded_author_ids: Collection[UUID]
    ) -> ChatMessage | None:
        """The message with this id when it is in the chat and visible by the rule above (what the
        history shows the caller); None otherwise."""
        ...


class MessageModerationRepository(Protocol):
    """Moderation of single messages and the staff thread snapshot (chats.md §2, §5.1; BRQ-09
    S2, A11; BRQ-13 A10). Messages come back with the served text: `None` for a removed one, so
    the stored text never leaves the database."""

    async def get_message(
        self, message_id: UUID, *, for_update: bool = False
    ) -> ChatMessage | None:
        """The message in any status; `for_update` takes its row lock."""
        ...

    async def get_moderation(self, message_id: UUID) -> MessageModeration | None:
        """The moderation columns of the message; None when it does not exist."""
        ...

    async def write_moderation(self, message_id: UUID, moderation: MessageModeration) -> None:
        """Write the status and the moderation columns; the text is left untouched."""
        ...

    async def list_thread(
        self, chat_id: UUID, around: ChatMessage, *, before: int, after: int
    ) -> Sequence[ChatMessage]:
        """Up to `before` messages of the chat created before `around` and up to `after` created
        after it, in any status, oldest first; `around` itself is not included."""
        ...
