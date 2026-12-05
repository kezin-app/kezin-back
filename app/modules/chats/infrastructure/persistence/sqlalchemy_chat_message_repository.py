from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row, Select, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chats.domain.entities import ChatMessage
from app.modules.chats.domain.enums import MessageKind, MessageStatus, SystemEvent
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import ChatMessageModel

# The text of a removed message stays in the row (chats.md §2) and never leaves the database.
_SERVED_TEXT = case(
    (ChatMessageModel.status == MessageStatus.REMOVED_BY_MODERATOR.value, None),
    else_=ChatMessageModel.text,
).label("served_text")


def _visible(
    statement: Select[Any],
    chat_id: UUID,
    excluded_author_ids: Collection[UUID],
    before: datetime | None,
    after: datetime | None,
) -> Select[Any]:
    statement = statement.where(
        ChatMessageModel.chat_id == chat_id,
        ChatMessageModel.status != MessageStatus.HIDDEN_PENDING_REVIEW.value,
    )
    if excluded_author_ids:
        # System messages have no author: `NOT IN` alone would drop them (NULL).
        statement = statement.where(
            or_(
                ChatMessageModel.author_id.is_(None),
                ChatMessageModel.author_id.not_in(excluded_author_ids),
            )
        )
    if before is not None:
        statement = statement.where(ChatMessageModel.created_at < before)
    if after is not None:
        statement = statement.where(ChatMessageModel.created_at > after)
    return statement


def served_message_columns() -> Select[Any]:
    """The message columns with the text a member may see (`None` for a removed message)."""
    return select(
        ChatMessageModel.id,
        ChatMessageModel.chat_id,
        ChatMessageModel.kind,
        ChatMessageModel.author_id,
        ChatMessageModel.system_event,
        _SERVED_TEXT,
        ChatMessageModel.contains_link,
        ChatMessageModel.client_message_id,
        ChatMessageModel.status,
        ChatMessageModel.created_at,
    )


def served_message(row: Row[Any]) -> ChatMessage:
    return ChatMessage(
        id=row.id,
        chat_id=row.chat_id,
        kind=MessageKind(row.kind),
        author_id=row.author_id,
        system_event=None if row.system_event is None else SystemEvent(row.system_event),
        text=row.served_text,
        contains_link=row.contains_link,
        client_message_id=row.client_message_id,
        status=MessageStatus(row.status),
        created_at=row.created_at,
    )


class SqlAlchemyChatMessageRepository:
    """Chat history reads over `ix_chat_messages_chat_created (chat_id, created_at DESC)`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_visible_messages(
        self,
        chat_id: UUID,
        *,
        excluded_author_ids: Collection[UUID],
        before: datetime | None,
        after: datetime | None,
        newest_first: bool,
        offset: int,
        limit: int,
    ) -> Sequence[ChatMessage]:
        statement = _visible(served_message_columns(), chat_id, excluded_author_ids, before, after)
        # `id` breaks a tie only if two rows ever shared a time, so the order stays total.
        if newest_first:
            statement = statement.order_by(
                ChatMessageModel.created_at.desc(), ChatMessageModel.id.desc()
            )
        else:
            statement = statement.order_by(
                ChatMessageModel.created_at.asc(), ChatMessageModel.id.asc()
            )
        rows = (await self._session.execute(statement.offset(offset).limit(limit))).all()
        return [served_message(row) for row in rows]

    async def get_visible_message(
        self, chat_id: UUID, message_id: UUID, *, excluded_author_ids: Collection[UUID]
    ) -> ChatMessage | None:
        statement = _visible(
            served_message_columns(), chat_id, excluded_author_ids, None, None
        ).where(ChatMessageModel.id == message_id)
        row = (await self._session.execute(statement)).one_or_none()
        return None if row is None else served_message(row)

    async def count_visible_messages(
        self,
        chat_id: UUID,
        *,
        excluded_author_ids: Collection[UUID],
        before: datetime | None,
        after: datetime | None,
    ) -> int:
        statement = _visible(
            select(func.count()).select_from(ChatMessageModel),
            chat_id,
            excluded_author_ids,
            before,
            after,
        )
        return int(await self._session.scalar(statement) or 0)
