"""Full-Protocol doubles for the chats tests (chats-design.md "Interim and test doubles")."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.common.contracts.event_facts import (
    EventFacts,
    EventViewerSummary,
)
from app.common.contracts.event_membership import (
    EventParticipationCounts,
    JoinAvailability,
    ParticipantFact,
    UserActiveParticipationCounts,
    UserEventRelation,
    ViewerRelation,
)
from app.common.contracts.people import PersonRefValue
from app.common.events.envelope import DomainEvent
from app.common.events.jobs import JobRequest
from app.modules.chats.domain.entities import Chat, ChatMessage, ChatReadMarker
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
class UnreadQuery:
    chat_id: UUID
    user_id: UUID
    after: datetime | None
    excluded_author_ids: frozenset[UUID]


@dataclass
class InMemoryChatRepository:
    chats: dict[UUID, Chat] = field(default_factory=dict)  # by event id
    messages: list[ChatMessage] = field(default_factory=list)
    content_deleted: list[UUID] = field(default_factory=list)
    markers: dict[tuple[UUID, UUID], ChatReadMarker] = field(default_factory=dict)
    unread: int = 0  # what `count_unread_messages` answers; the formula is tested on PostgreSQL
    unread_queries: list[UnreadQuery] = field(default_factory=list)

    def add(self, chat: Chat) -> Chat:
        self.chats[chat.event_id] = chat
        return chat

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

    async def get_chat(self, chat_id: UUID) -> Chat | None:
        return next((chat for chat in self.chats.values() if chat.id == chat_id), None)

    async def get_read_marker(self, chat_id: UUID, user_id: UUID) -> ChatReadMarker | None:
        return self.markers.get((chat_id, user_id))

    async def count_unread_messages(
        self,
        chat_id: UUID,
        user_id: UUID,
        after: datetime | None,
        excluded_author_ids: Collection[UUID],
    ) -> int:
        self.unread_queries.append(
            UnreadQuery(chat_id, user_id, after, frozenset(excluded_author_ids))
        )
        return self.unread


@dataclass
class FakeMembership:
    """`EventMembershipReader`: `going` holds the (event_id, user_id) pairs of going users."""

    going: set[tuple[UUID, UUID]] = field(default_factory=set)
    calls: list[tuple[UUID, UUID]] = field(default_factory=list)

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        self.calls.append((event_id, user_id))
        return (event_id, user_id) in self.going

    async def get_viewer_relation(self, event_id: UUID, user_id: UUID) -> ViewerRelation:
        going = (event_id, user_id) in self.going
        return ViewerRelation.GOING if going else ViewerRelation.NONE

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        raise AssertionError("not read by chats")

    async def list_joined_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return [user for event, user in self.going if event == event_id]

    async def list_waitlisted_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return []

    async def list_participants(self, event_id: UUID) -> Sequence[ParticipantFact]:
        raise AssertionError("not read by chats")

    async def count_joined(self, event_id: UUID) -> int:
        return len(await self.list_joined_user_ids(event_id))

    async def count_confirmations(self, event_id: UUID) -> int:
        raise AssertionError("not read by chats")

    async def get_counts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventParticipationCounts]:
        raise AssertionError("not read by chats")

    async def count_user_active(self, user_id: UUID) -> UserActiveParticipationCounts:
        raise AssertionError("not read by chats")

    async def get_going_counts_at_start(self, event_ids: Sequence[UUID]) -> Mapping[UUID, int]:
        raise AssertionError("not read by chats")

    async def get_join_availability(
        self, event_ids: Sequence[UUID], viewer_id: UUID
    ) -> Mapping[UUID, JoinAvailability]:
        raise AssertionError("not read by chats")


@dataclass
class FakeBlocks:
    """`BlockReader`: `pairs` holds (blocker, blocked); one direction only."""

    pairs: set[tuple[UUID, UUID]] = field(default_factory=set)

    async def has_blocked(self, blocker_id: UUID, blocked_id: UUID) -> bool:
        return (blocker_id, blocked_id) in self.pairs

    async def has_blocked_batch(
        self, pairs: Collection[tuple[UUID, UUID]]
    ) -> frozenset[tuple[UUID, UUID]]:
        return frozenset(pair for pair in pairs if pair in self.pairs)

    async def get_blocker_ids(self, user_id: UUID) -> frozenset[UUID]:
        return frozenset(blocker for blocker, blocked in self.pairs if blocked == user_id)

    async def get_blocked_ids(self, user_id: UUID) -> frozenset[UUID]:
        return frozenset(blocked for blocker, blocked in self.pairs if blocker == user_id)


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


@dataclass
class HistoryQuery:
    chat_id: UUID
    excluded_author_ids: frozenset[UUID]
    before: datetime | None
    after: datetime | None
    newest_first: bool
    offset: int
    limit: int


@dataclass
class InMemoryChatMessageRepository:
    """`ChatMessageRepository` that answers `page` and `total` and records the query; the
    filters and the order are tested on PostgreSQL."""

    page: list[ChatMessage] = field(default_factory=list)
    total: int = 0
    queries: list[HistoryQuery] = field(default_factory=list)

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
        self.queries.append(
            HistoryQuery(
                chat_id,
                frozenset(excluded_author_ids),
                before,
                after,
                newest_first,
                offset,
                limit,
            )
        )
        return list(self.page)

    async def count_visible_messages(
        self,
        chat_id: UUID,
        *,
        excluded_author_ids: Collection[UUID],
        before: datetime | None,
        after: datetime | None,
    ) -> int:
        return self.total


@dataclass
class FakePeople:
    """`PersonReader` over a dict; records each `get_person_refs` call."""

    people: dict[UUID, PersonRefValue] = field(default_factory=dict)
    calls: list[frozenset[UUID]] = field(default_factory=list)

    def add(self, user_id: UUID, name: str, *, is_deleted: bool = False) -> PersonRefValue:
        person = PersonRefValue(
            user_id=user_id,
            display_name=name,
            avatar=None,
            is_deleted=is_deleted,
            is_commercial=False,
        )
        self.people[user_id] = person
        return person

    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        self.calls.append(frozenset(user_ids))
        return {i: self.people[i] for i in user_ids if i in self.people}

    async def search_by_display_name(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[PersonRefValue], int]:
        raise AssertionError("not read by chats")
