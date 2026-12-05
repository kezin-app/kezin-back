"""Full-Protocol doubles for the ports and the repository the chats use cases read."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.common.contracts.event_facts import EventFacts, EventViewerSummary
from app.common.contracts.event_membership import (
    EventParticipationCounts,
    JoinAvailability,
    ParticipantFact,
    UserActiveParticipationCounts,
    UserEventRelation,
    ViewerRelation,
)
from app.modules.chats.domain.entities import Chat, ChatReadMarker
from app.modules.chats.domain.enums import ChatState

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def make_chat(**overrides: object) -> Chat:
    chat = Chat(
        id=uuid4(),
        event_id=uuid4(),
        organizer_id=uuid4(),
        state=ChatState.OPEN,
        event_end_at=NOW + timedelta(days=1),
        cancelled_at=None,
        read_only_at=NOW + timedelta(days=8),
        frozen_at=None,
        read_only_since=None,
        deleted_at=None,
        created_at=NOW - timedelta(days=1),
        updated_at=NOW - timedelta(days=1),
    )
    return replace(chat, **overrides)  # type: ignore[arg-type]


def make_event_facts(event_id: UUID, organizer_id: UUID) -> EventFacts:
    return EventFacts(
        event_id=event_id,
        organizer_id=organizer_id,
        type="public",
        state="published",
        title="Board games night",
        category_id=uuid4(),
        city_id=uuid4(),
        start_at=NOW + timedelta(hours=20),
        end_at=NOW + timedelta(days=1),
        capacity=10,
        join_policy="open",
        restriction=None,
        place_id=None,
        place_name=None,
        location_text="Abay 1",
        location_lat=43.25,
        location_lng=76.92,
        meeting_point_text=None,
        cover_media_id=None,
        cancelled_at=None,
        first_published_at=NOW - timedelta(days=1),
        last_material_change_at=None,
        review_round=0,
    )


@dataclass
class UnreadQuery:
    chat_id: UUID
    user_id: UUID
    after: datetime | None
    excluded_author_ids: frozenset[UUID]


@dataclass
class FakeChatRepository:
    chats: dict[UUID, Chat] = field(default_factory=dict)
    markers: dict[tuple[UUID, UUID], ChatReadMarker] = field(default_factory=dict)
    unread: int = 0
    unread_queries: list[UnreadQuery] = field(default_factory=list)

    def add(self, chat: Chat) -> Chat:
        self.chats[chat.id] = chat
        return chat

    async def get_chat(self, chat_id: UUID) -> Chat | None:
        return self.chats.get(chat_id)

    async def get_chat_by_event(self, event_id: UUID) -> Chat | None:
        return next((chat for chat in self.chats.values() if chat.event_id == event_id), None)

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
class FakeEventReader:
    """`EventReader`: only `get_event` and `get_events` answer; the rest are not read here."""

    events: dict[UUID, EventFacts] = field(default_factory=dict)

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        return self.events.get(event_id)

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        return {
            event_id: self.events[event_id] for event_id in event_ids if event_id in self.events
        }

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        raise AssertionError("not read by chats")

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        raise AssertionError("not read by chats")

    async def list_recommended_event_ids(
        self,
        city_id: UUID,
        category_ids: Sequence[UUID],
        starting_after: datetime,
        limit: int,
    ) -> Sequence[UUID]:
        raise AssertionError("not read by chats")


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
