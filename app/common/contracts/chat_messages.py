"""Chat message reader. Owner: chats. Consumer: reports (moderator view of a reported thread,
BRQ-09 4.2; BRQ-13 S1 step 3).

Message targets themselves go through `ModerationTargetReader`. Until the chats epic, reports
binds this reader to an `INTERIM (epic 10)` adapter.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True)
class ChatMessageSnapshotItem:
    message_id: UUID
    author_id: UUID | None
    kind: Literal["user", "system"]
    text: str | None
    status: str
    created_at: datetime


@dataclass(frozen=True)
class ChatMessageSnapshot:
    chat_id: UUID
    event_id: UUID
    target: ChatMessageSnapshotItem
    surrounding: Sequence[ChatMessageSnapshotItem]


class ChatMessageReader(Protocol):
    async def snapshot_thread(
        self, chat_id: UUID, around_message_id: UUID, limit: int
    ) -> ChatMessageSnapshot: ...
