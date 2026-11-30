"""INTERIM (epic 10): stands in for chats `ChatMessageReader` until epic 19.

No chat exists yet, so `ModerationTargetReader` finds no message and no case can ask for a
thread; the call is unreachable until the chats epic and fails loudly if it is ever made.
"""

from uuid import UUID

from app.common.contracts.chat_messages import ChatMessageSnapshot


class EmptyChatMessageReader:
    """INTERIM (epic 10): stands in for chats `ChatMessageReader` until epic 19."""

    async def snapshot_thread(
        self, chat_id: UUID, around_message_id: UUID, limit: int
    ) -> ChatMessageSnapshot:
        raise NotImplementedError("ChatMessageReader.snapshot_thread arrives with the chats epic")
