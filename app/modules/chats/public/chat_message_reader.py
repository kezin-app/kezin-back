"""`ChatMessageReader` of chats (`_ports.md`, chats.md §5.1, §9; BRQ-09 4.2, R7; BRQ-13 S1 step
3). Consumer: reports (the moderator view of a reported thread; reports audits the read)."""

from typing import Final
from uuid import UUID

from app.common.contracts.chat_messages import ChatMessageSnapshot
from app.modules.chats.application.mappers.message_snapshot_mapper import to_snapshot_item
from app.modules.chats.domain.enums import ChatState
from app.modules.chats.domain.exceptions import ChatMessageNotFoundError
from app.modules.chats.domain.interfaces.repositories import (
    ChatRepository,
    MessageModerationRepository,
)

MAX_SURROUNDING: Final = 20


class ChatsChatMessageReader:
    """The message and `limit` messages around it, half before and half after (10 and 10 for
    the default 20, Decision D-19), oldest first, capped at 20 (Decision D-CHT-38).

    Staff see every status, a message hidden at triage included, since they review it; the text
    of a removed message is `None` (it stays in the row, chats.md §2). A message that is not in
    the chat, or a deleted chat, is `CHAT_MESSAGE_NOT_FOUND`.
    """

    def __init__(self, chats: ChatRepository, messages: MessageModerationRepository) -> None:
        self._chats = chats
        self._messages = messages

    async def snapshot_thread(
        self, chat_id: UUID, around_message_id: UUID, limit: int
    ) -> ChatMessageSnapshot:
        chat = await self._chats.get_chat(chat_id)
        message = await self._messages.get_message(around_message_id)
        if (
            chat is None
            or chat.state == ChatState.DELETED
            or message is None
            or message.chat_id != chat_id
        ):
            raise ChatMessageNotFoundError()
        surrounding = max(0, min(limit, MAX_SURROUNDING))
        before = surrounding // 2
        thread = await self._messages.list_thread(
            chat_id, message, before=before, after=surrounding - before
        )
        return ChatMessageSnapshot(
            chat_id=chat.id,
            event_id=chat.event_id,
            target=to_snapshot_item(message),
            surrounding=tuple(to_snapshot_item(item) for item in thread),
        )
