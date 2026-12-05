"""`ChatUnreadReader` of chats (`_ports.md`, chats.md §5.1; BRQ-08 S1 step 3, R7, AC12, AC13;
BRQ-09 R8, AC11, AC12). Consumer: plans (the chat entry of My events and the tab badge)."""

from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.chat_unread import ChatState, ChatUnreadInfo
from app.modules.chats.domain.enums import ChatState as StoredChatState
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.rules.chat_view import reports_unread


class ChatsChatUnreadReader:
    """One entry per asked event that has a chat that is not deleted; an event without a chat
    (draft, under review, never published) or with a deleted chat has no entry (D-CHT-2).

    A read-only or frozen chat is `read_only` with 0 unread (D-19, D-CHT-12). An open chat counts
    with the same formula as `chats_get_chat_by_event` and `chats_update_read_marker` (chats.md
    §2), so the event page, the item and the badge agree (BRQ-09 AC11). Membership is not
    checked: plans asks only for the caller's chat-eligible items (Decision D-CHT-29). Two
    queries plus one block read, whatever the number of events.
    """

    def __init__(self, chats: ChatRepository, blocks: BlockReader) -> None:
        self._chats = chats
        self._blocks = blocks

    async def get_unread(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, ChatUnreadInfo]:
        chats = [
            chat
            for chat in await self._chats.list_chats_by_event_ids(set(event_ids))
            if chat.state != StoredChatState.DELETED
        ]
        open_chat_ids = [chat.id for chat in chats if reports_unread(chat)]
        counts: Mapping[UUID, int] = {}
        if open_chat_ids:
            counts = await self._chats.count_unread_by_chat(
                user_id, open_chat_ids, await self._blocks.get_blocked_ids(user_id)
            )
        return {
            chat.event_id: ChatUnreadInfo(
                event_id=chat.event_id,
                chat_id=chat.id,
                state=ChatState.OPEN if reports_unread(chat) else ChatState.READ_ONLY,
                unread_count=counts.get(chat.id, 0),
            )
            for chat in chats
        }
