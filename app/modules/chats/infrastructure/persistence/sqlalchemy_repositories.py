from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, delete, func, or_, select, text, update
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


def _unread_conditions(
    user_id: UUID, excluded_author_ids: Collection[UUID]
) -> list[ColumnElement[Any]]:
    """The unread formula of chats.md §2 except the marker bound, shared by every unread count:
    user messages with status `sent` of another author the user has not blocked. System messages
    and hidden or removed messages never count."""
    conditions: list[ColumnElement[Any]] = [
        ChatMessageModel.kind == MessageKind.USER.value,
        ChatMessageModel.status == MessageStatus.SENT.value,
        ChatMessageModel.author_id != user_id,
    ]
    if excluded_author_ids:
        conditions.append(ChatMessageModel.author_id.not_in(excluded_author_ids))
    return conditions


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
        model = await self._session.get(
            ChatReadMarkerModel, (chat_id, user_id), populate_existing=True
        )
        return None if model is None else read_marker_from_model(model)

    async def count_unread_messages(
        self,
        chat_id: UUID,
        user_id: UUID,
        after: datetime | None,
        excluded_author_ids: Collection[UUID],
    ) -> int:
        """Uses `ix_chat_messages_chat_created (chat_id, created_at DESC)`."""
        conditions = [
            ChatMessageModel.chat_id == chat_id,
            *_unread_conditions(user_id, excluded_author_ids),
        ]
        if after is not None:
            conditions.append(ChatMessageModel.created_at > after)
        statement = select(func.count()).select_from(ChatMessageModel).where(*conditions)
        return int(await self._session.scalar(statement) or 0)

    async def count_unread_by_chat(
        self, user_id: UUID, chat_ids: Collection[UUID], excluded_author_ids: Collection[UUID]
    ) -> Mapping[UUID, int]:
        """One grouped count over `ix_chat_messages_chat_created`, each chat after the user's
        marker (`chat_read_markers` primary key)."""
        if not chat_ids:
            return {}
        statement = (
            select(ChatMessageModel.chat_id, func.count())
            .select_from(ChatMessageModel)
            .outerjoin(
                ChatReadMarkerModel,
                and_(
                    ChatReadMarkerModel.chat_id == ChatMessageModel.chat_id,
                    ChatReadMarkerModel.user_id == user_id,
                ),
            )
            .where(
                ChatMessageModel.chat_id.in_(chat_ids),
                *_unread_conditions(user_id, excluded_author_ids),
                or_(
                    ChatReadMarkerModel.last_read_created_at.is_(None),
                    ChatMessageModel.created_at > ChatReadMarkerModel.last_read_created_at,
                ),
            )
            .group_by(ChatMessageModel.chat_id)
        )
        rows = (await self._session.execute(statement)).all()
        return {row[0]: int(row[1]) for row in rows}

    async def move_read_marker(self, marker: ChatReadMarker) -> bool:
        """One statement: insert, or update only a marker that is behind, so two devices that
        race never move it back."""
        statement = (
            insert(ChatReadMarkerModel)
            .values(
                chat_id=marker.chat_id,
                user_id=marker.user_id,
                last_read_message_id=marker.last_read_message_id,
                last_read_created_at=marker.last_read_created_at,
                updated_at=marker.updated_at,
            )
            .on_conflict_do_update(
                index_elements=["chat_id", "user_id"],
                set_={
                    "last_read_message_id": marker.last_read_message_id,
                    "last_read_created_at": marker.last_read_created_at,
                    "updated_at": marker.updated_at,
                },
                where=ChatReadMarkerModel.last_read_created_at < marker.last_read_created_at,
            )
            .returning(ChatReadMarkerModel.chat_id)
        )
        return (await self._session.execute(statement)).scalar_one_or_none() is not None

    async def list_chats_by_event_ids(self, event_ids: Collection[UUID]) -> Sequence[Chat]:
        if not event_ids:
            return []
        models = await self._session.scalars(
            select(ChatModel).where(ChatModel.event_id.in_(event_ids))
        )
        return [chat_from_model(model) for model in models]

    async def list_open_chats_with_author_messages(self, author_id: UUID) -> Sequence[Chat]:
        """Uses `ix_chat_messages_author_created (author_id, created_at)`."""
        authored = (
            select(ChatMessageModel.chat_id)
            .where(
                ChatMessageModel.author_id == author_id,
                ChatMessageModel.kind == MessageKind.USER.value,
                ChatMessageModel.status == MessageStatus.SENT.value,
            )
            .distinct()
        )
        models = await self._session.scalars(
            select(ChatModel)
            .where(
                ChatModel.id.in_(authored),
                ChatModel.state == ChatState.OPEN.value,
                ChatModel.frozen_at.is_(None),
            )
            .order_by(ChatModel.id)
        )
        return [chat_from_model(model) for model in models]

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

    async def delete_read_markers_of_user(self, user_id: UUID) -> int:
        result = await self._session.execute(
            delete(ChatReadMarkerModel)
            .where(ChatReadMarkerModel.user_id == user_id)
            .returning(ChatReadMarkerModel.chat_id)
        )
        return len(result.scalars().all())
