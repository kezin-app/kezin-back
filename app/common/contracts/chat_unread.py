"""Chat unread reader. Owner: chats. Consumer: plans (the chat entry and unread count of My
events, BRQ-08 S1 step 3, R7, AC12, AC13).

Until the plans epic is built nothing consumes it; chats binds the real implementation.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from uuid import UUID


class ChatState(StrEnum):
    OPEN = "open"
    READ_ONLY = "read_only"


@dataclass(frozen=True)
class ChatUnreadInfo:
    event_id: UUID
    chat_id: UUID
    state: ChatState
    unread_count: int  # 0 when read_only


class ChatUnreadReader(Protocol):
    async def get_unread(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, ChatUnreadInfo]: ...
