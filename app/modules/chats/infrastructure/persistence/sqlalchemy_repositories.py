from collections.abc import Collection, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chats.domain.entities import Chat, ChatMessage, ChatReadMarker
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus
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


def read_marker_from_model(model: ChatReadMarkerModel) -> ChatReadMarker:
    return ChatReadMarker(
        chat_id=model.chat_id,
        user_id=model.user_id,
        last_read_message_id=model.last_read_message_id,
        last_read_created_at=model.last_read_created_at,
        updated_at=model.updated_at,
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

    async def get_chat(self, chat_id: UUID, *, for_update: bool = False) -> Chat | None:
        model = await self._session.get(ChatModel, chat_id, with_for_update=for_update)
        return None if model is None else chat_from_model(model)

    async def get_read_marker(self, chat_id: UUID, user_id: UUID) -> ChatReadMarker | None:
        model = await self._session.get(ChatReadMarkerModel, (chat_id, user_id))
        return None if model is None else read_marker_from_model(model)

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

    async def list_author_message_times_since(
        self, author_id: UUID, since: datetime
    ) -> Sequence[datetime]:
        """Uses `ix_chat_messages_author_created (author_id, created_at)`."""
        rows = await self._session.scalars(
            select(ChatMessageModel.created_at)
            .where(
                ChatMessageModel.author_id == author_id,
                ChatMessageModel.kind == MessageKind.USER.value,
                ChatMessageModel.created_at > since,
            )
            .order_by(ChatMessageModel.created_at)
        )
        return list(rows)

    async def close_due_chats(self, now: datetime, *, limit: int) -> Sequence[Chat]:
        due = (
            select(ChatModel.id)
            .where(ChatModel.state == ChatState.OPEN.value, ChatModel.read_only_at <= now)
            .order_by(ChatModel.read_only_at, ChatModel.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .cte("due_chats")
            .prefix_with("MATERIALIZED")
        )
        rows = await self._session.scalars(
            update(ChatModel)
            .where(
                ChatModel.id == due.c.id,
                ChatModel.state == ChatState.OPEN.value,
                ChatModel.read_only_at <= now,
            )
            .values(state=ChatState.READ_ONLY.value, read_only_since=now, updated_at=func.now())
            .returning(ChatModel)
            .execution_options(synchronize_session=False)
        )
        return sorted((chat_from_model(row) for row in rows), key=lambda c: (c.read_only_at, c.id))
