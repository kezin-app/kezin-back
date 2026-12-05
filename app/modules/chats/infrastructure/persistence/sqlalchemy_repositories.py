from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chats.domain.entities import Chat, ChatReadMarker
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
    ChatReadMarkerModel,
)


def _chat(row: ChatModel) -> Chat:
    return Chat(
        id=row.id,
        event_id=row.event_id,
        organizer_id=row.organizer_id,
        state=ChatState(row.state),
        event_end_at=row.event_end_at,
        cancelled_at=row.cancelled_at,
        read_only_at=row.read_only_at,
        frozen_at=row.frozen_at,
        read_only_since=row.read_only_since,
        deleted_at=row.deleted_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _marker(row: ChatReadMarkerModel) -> ChatReadMarker:
    return ChatReadMarker(
        chat_id=row.chat_id,
        user_id=row.user_id,
        last_read_message_id=row.last_read_message_id,
        last_read_created_at=row.last_read_created_at,
        updated_at=row.updated_at,
    )


class SqlAlchemyChatRepository:
    """The chats tables over one session. Reads only take no lock; nothing here commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_chat(self, chat_id: UUID) -> Chat | None:
        row = await self._session.get(ChatModel, chat_id)
        return _chat(row) if row is not None else None

    async def get_chat_by_event(self, event_id: UUID) -> Chat | None:
        row = await self._session.scalar(select(ChatModel).where(ChatModel.event_id == event_id))
        return _chat(row) if row is not None else None

    async def get_read_marker(self, chat_id: UUID, user_id: UUID) -> ChatReadMarker | None:
        row = await self._session.get(ChatReadMarkerModel, (chat_id, user_id))
        return _marker(row) if row is not None else None

    async def count_unread_messages(
        self,
        chat_id: UUID,
        user_id: UUID,
        after: datetime | None,
        excluded_author_ids: Collection[UUID],
    ) -> int:
        """Uses `ix_chat_messages_chat_created (chat_id, created_at DESC)`."""
        statement = (
            select(func.count())
            .select_from(ChatMessageModel)
            .where(
                ChatMessageModel.chat_id == chat_id,
                ChatMessageModel.kind == MessageKind.USER.value,
                ChatMessageModel.status == MessageStatus.SENT.value,
                ChatMessageModel.author_id != user_id,
            )
        )
        if after is not None:
            statement = statement.where(ChatMessageModel.created_at > after)
        if excluded_author_ids:
            statement = statement.where(ChatMessageModel.author_id.not_in(excluded_author_ids))
        return int(await self._session.scalar(statement) or 0)
