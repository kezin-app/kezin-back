"""Full-Protocol doubles for the chats tests (chats-design.md "Interim and test doubles")."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.common.contracts.event_facts import (
    EventFacts,
    EventViewerSummary,
)
from app.common.events.envelope import DomainEvent
from app.common.events.jobs import JobRequest
from app.modules.chats.domain.entities import Chat, ChatMessage
from app.modules.chats.domain.enums import ChatState

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def make_facts(event_id: UUID, **overrides: Any) -> EventFacts:
    values: dict[str, Any] = {
        "event_id": event_id,
        "organizer_id": uuid4(),
        "type": "public",
        "state": "published",
        "title": "Board games",
        "category_id": uuid4(),
        "city_id": uuid4(),
        "start_at": NOW + timedelta(days=2),
        "end_at": NOW + timedelta(days=2, hours=3),
        "capacity": 10,
        "join_policy": "open",
        "restriction": None,
        "place_id": None,
        "place_name": None,
        "location_text": "Abay 1",
        "location_lat": 43.2,
        "location_lng": 76.9,
        "meeting_point_text": None,
        "cover_media_id": None,
        "cancelled_at": None,
        "first_published_at": NOW,
        "last_material_change_at": None,
        "review_round": 0,
    }
    values.update(overrides)
    return EventFacts(**values)


@dataclass
class FakeEventReader:
    """`EventReader` over a dict; methods chats does not use return nothing."""

    events: dict[UUID, EventFacts] = field(default_factory=dict)

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        return self.events.get(event_id)

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        return {i: self.events[i] for i in event_ids if i in self.events}

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        return ()

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        return {}

    async def list_recommended_event_ids(
        self,
        city_id: UUID,
        category_ids: Sequence[UUID],
        starting_after: datetime,
        limit: int,
    ) -> Sequence[UUID]:
        return ()


@dataclass
class FakeOutbox:
    events: list[DomainEvent] = field(default_factory=list)

    async def emit(self, event: DomainEvent) -> Any:
        self.events.append(event)
        return event

    async def request_job(self, request: JobRequest) -> UUID:
        raise AssertionError("chats lifecycle requests no job")


@dataclass
class InMemoryChatRepository:
    chats: dict[UUID, Chat] = field(default_factory=dict)  # by event id
    messages: list[ChatMessage] = field(default_factory=list)
    content_deleted: list[UUID] = field(default_factory=list)

    async def lock_event(self, event_id: UUID) -> None:
        return None

    async def get_by_event(self, event_id: UUID, *, for_update: bool = False) -> Chat | None:
        return self.chats.get(event_id)

    async def create(self, chat: Chat) -> bool:
        if chat.event_id in self.chats:
            return False
        self.chats[chat.event_id] = chat
        return True

    async def update_lifecycle(self, chat: Chat) -> None:
        self.chats[chat.event_id] = chat

    async def get_last_message_created_at(self, chat_id: UUID) -> datetime | None:
        times = [m.created_at for m in self.messages if m.chat_id == chat_id]
        return max(times, default=None)

    async def add_message(self, message: ChatMessage) -> None:
        self.messages.append(message)

    async def delete_content(self, chat_id: UUID) -> None:
        self.messages = [m for m in self.messages if m.chat_id != chat_id]
        self.content_deleted.append(chat_id)


def make_chat(**overrides: Any) -> Chat:
    end = overrides.pop("event_end_at", NOW + timedelta(days=1))
    chat = Chat(
        id=uuid4(),
        event_id=uuid4(),
        organizer_id=uuid4(),
        state=ChatState.OPEN,
        event_end_at=end,
        cancelled_at=None,
        read_only_at=end + timedelta(days=7),
        frozen_at=None,
        read_only_since=None,
        deleted_at=None,
        created_at=NOW - timedelta(days=1),
    )
    return replace(chat, **overrides)
