"""`PersonalDataExportProvider` of chats (chats.md §5.1, `_ports.md`; BRQ-02 S6.1, R8, AC10;
BRQ-09 A11).

The user's own rows only (Decision D-CHT-52): the user messages they wrote, in every status and
with their own text (a hidden or removed message included, since the text is theirs), and their
read markers. Each row names the chat by its meetup `event_id`. Other people never appear: no
message of another member, no organizer id, no moderation case or staff id; the user's place in
a chat is given only by `role` (`organizer` or `participant`). System messages are not the
user's. The export job passes no session, so the provider opens one read session per call and
never writes. Bound in `app/core/dependencies.py` and listed in `EXPECTED_EXPORT_MODULES`.
"""

from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.domain.enums import MessageKind
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
    ChatReadMarkerModel,
)


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


def _role(organizer_id: UUID, user_id: UUID) -> str:
    return "organizer" if organizer_id == user_id else "participant"


class ChatsPersonalDataExportReader:
    module = "chats"

    def __init__(self, sessions: Callable[[], AbstractAsyncContextManager[AsyncSession]]) -> None:
        self._sessions = sessions

    async def export_user_data(self, user_id: UUID) -> Mapping[str, object]:
        try:
            async with self._sessions() as session:
                section = await self._export(session, user_id)
                await session.rollback()
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError("database") from exc
        return section

    async def _export(self, session: AsyncSession, user_id: UUID) -> Mapping[str, object]:
        messages = await session.execute(
            select(ChatMessageModel, ChatModel.event_id, ChatModel.organizer_id)
            .join(ChatModel, ChatModel.id == ChatMessageModel.chat_id)
            .where(
                ChatMessageModel.author_id == user_id,
                ChatMessageModel.kind == MessageKind.USER.value,
            )
            .order_by(ChatMessageModel.created_at, ChatMessageModel.id)
        )
        markers = await session.execute(
            select(ChatReadMarkerModel, ChatModel.event_id, ChatModel.organizer_id)
            .join(ChatModel, ChatModel.id == ChatReadMarkerModel.chat_id)
            .where(ChatReadMarkerModel.user_id == user_id)
            .order_by(ChatReadMarkerModel.updated_at, ChatReadMarkerModel.chat_id)
        )
        return {
            "chat_messages": [
                _message(row, event_id, _role(organizer_id, user_id))
                for row, event_id, organizer_id in messages
            ],
            "chat_read_markers": [
                _marker(row, event_id, _role(organizer_id, user_id))
                for row, event_id, organizer_id in markers
            ],
        }


def _message(row: ChatMessageModel, event_id: UUID, role: str) -> dict[str, object]:
    return {
        "event_id": str(event_id),
        "role": role,
        "text": row.text,
        "contains_link": row.contains_link,
        "status": row.status,
        "created_at": row.created_at.isoformat(),
        "hidden_at": _iso(row.hidden_at),
        "removed_at": _iso(row.removed_at),
    }


def _marker(row: ChatReadMarkerModel, event_id: UUID, role: str) -> dict[str, object]:
    return {
        "event_id": str(event_id),
        "role": role,
        "last_read_at": row.last_read_created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }
