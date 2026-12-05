from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chats.domain.entities import ChatMessage, MessageModeration
from app.modules.chats.domain.enums import MessageStatus
from app.modules.chats.infrastructure.persistence.sqlalchemy_chat_message_repository import (
    served_message,
    served_message_columns,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import ChatMessageModel


class SqlAlchemyMessageModerationRepository:
    """Message moderation and the thread snapshot over `chat_messages`; the stored text of a
    removed message is never read (chats.md §2)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_message(
        self, message_id: UUID, *, for_update: bool = False
    ) -> ChatMessage | None:
        statement = served_message_columns().where(ChatMessageModel.id == message_id)
        if for_update:
            statement = statement.with_for_update(of=ChatMessageModel)
        row = (await self._session.execute(statement)).one_or_none()
        return None if row is None else served_message(row)

    async def get_moderation(self, message_id: UUID) -> MessageModeration | None:
        row = (
            await self._session.execute(
                select(
                    ChatMessageModel.status,
                    ChatMessageModel.hidden_at,
                    ChatMessageModel.moderation_case_id,
                    ChatMessageModel.removed_at,
                    ChatMessageModel.removed_by_staff_id,
                ).where(ChatMessageModel.id == message_id)
            )
        ).one_or_none()
        if row is None:
            return None
        return MessageModeration(
            status=MessageStatus(row.status),
            hidden_at=row.hidden_at,
            moderation_case_id=row.moderation_case_id,
            removed_at=row.removed_at,
            removed_by_staff_id=row.removed_by_staff_id,
        )

    async def write_moderation(self, message_id: UUID, moderation: MessageModeration) -> None:
        await self._session.execute(
            update(ChatMessageModel)
            .where(ChatMessageModel.id == message_id)
            .values(
                status=moderation.status.value,
                hidden_at=moderation.hidden_at,
                moderation_case_id=moderation.moderation_case_id,
                removed_at=moderation.removed_at,
                removed_by_staff_id=moderation.removed_by_staff_id,
            )
        )

    async def list_thread(
        self, chat_id: UUID, around: ChatMessage, *, before: int, after: int
    ) -> Sequence[ChatMessage]:
        in_chat = served_message_columns().where(
            ChatMessageModel.chat_id == chat_id, ChatMessageModel.id != around.id
        )
        earlier = (
            in_chat.where(ChatMessageModel.created_at <= around.created_at)
            .order_by(ChatMessageModel.created_at.desc(), ChatMessageModel.id.desc())
            .limit(before)
        )
        later = (
            in_chat.where(ChatMessageModel.created_at > around.created_at)
            .order_by(ChatMessageModel.created_at.asc(), ChatMessageModel.id.asc())
            .limit(after)
        )
        earlier_rows = (await self._session.execute(earlier)).all() if before > 0 else []
        later_rows = (await self._session.execute(later)).all() if after > 0 else []
        return [served_message(row) for row in reversed(earlier_rows)] + [
            served_message(row) for row in later_rows
        ]
