from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chats.domain.entities import Chat, ChatMessage
from app.modules.chats.domain.enums import ChatState
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
    ChatReadMarkerModel,
)


def chat_from_model(model: ChatModel) -> Chat:
    return Chat(
        id=model.id,
        event_id=model.event_id,
        organizer_id=model.organizer_id,
        state=ChatState(model.state),
        event_end_at=model.event_end_at,
        cancelled_at=model.cancelled_at,
        read_only_at=model.read_only_at,
        frozen_at=model.frozen_at,
        read_only_since=model.read_only_since,
        deleted_at=model.deleted_at,
        created_at=model.created_at,
    )


_EVENT_LOCK_PREFIX = "chats.event:"


class SqlAlchemyChatRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_event(self, event_id: UUID) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{_EVENT_LOCK_PREFIX}{event_id}"},
        )

    async def get_by_event(self, event_id: UUID, *, for_update: bool = False) -> Chat | None:
        statement = select(ChatModel).where(ChatModel.event_id == event_id)
        if for_update:
            statement = statement.with_for_update()
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else chat_from_model(model)

    async def create(self, chat: Chat) -> bool:
        result = await self._session.execute(
            insert(ChatModel)
            .values(
                id=chat.id,
                event_id=chat.event_id,
                organizer_id=chat.organizer_id,
                state=chat.state.value,
                event_end_at=chat.event_end_at,
                cancelled_at=chat.cancelled_at,
                read_only_at=chat.read_only_at,
                frozen_at=chat.frozen_at,
                read_only_since=chat.read_only_since,
                deleted_at=chat.deleted_at,
                created_at=chat.created_at,
                updated_at=chat.created_at,
            )
            .on_conflict_do_nothing(index_elements=["event_id"])
            .returning(ChatModel.id)
        )
        return result.scalar_one_or_none() is not None

    async def update_lifecycle(self, chat: Chat) -> None:
        await self._session.execute(
            update(ChatModel)
            .where(ChatModel.id == chat.id)
            .values(
                state=chat.state.value,
                event_end_at=chat.event_end_at,
                cancelled_at=chat.cancelled_at,
                read_only_at=chat.read_only_at,
                frozen_at=chat.frozen_at,
                read_only_since=chat.read_only_since,
                deleted_at=chat.deleted_at,
                updated_at=func.now(),
            )
            .execution_options(synchronize_session=False)
        )

    async def get_last_message_created_at(self, chat_id: UUID) -> datetime | None:
        return await self._session.scalar(
            select(func.max(ChatMessageModel.created_at)).where(ChatMessageModel.chat_id == chat_id)
        )

    async def add_message(self, message: ChatMessage) -> None:
        self._session.add(
            ChatMessageModel(
                id=message.id,
                chat_id=message.chat_id,
                kind=message.kind.value,
                author_id=message.author_id,
                system_event=None if message.system_event is None else message.system_event.value,
                text=message.text,
                contains_link=message.contains_link,
                client_message_id=message.client_message_id,
                status=message.status.value,
                created_at=message.created_at,
            )
        )
        await self._session.flush()

    async def delete_content(self, chat_id: UUID) -> None:
        await self._session.execute(
            delete(ChatReadMarkerModel).where(ChatReadMarkerModel.chat_id == chat_id)
        )
        await self._session.execute(
            delete(ChatMessageModel).where(ChatMessageModel.chat_id == chat_id)
        )
