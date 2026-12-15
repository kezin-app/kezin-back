"""Full-Protocol doubles for the chats tests (chats-design.md "Interim and test doubles")."""

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from app.common.contracts.access_tokens import AccessTokenClaims
from app.common.contracts.accounts import (
    AccountRole,
    AccountSummary,
    NotificationProfile,
    StaffRole,
)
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
from app.common.exceptions.base import ApplicationError, DependencyUnavailableError
from app.common.idempotency.entities import StoredResponse
from app.modules.chats.domain.entities import (
    Chat,
    ChatMessage,
    ChatReadMarker,
    MessageModeration,
)
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus
from app.modules.chats.domain.interfaces.stores import RealtimeFrame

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
    unread_by_chat: dict[UUID, int] = field(default_factory=dict)  # `count_unread_by_chat`
    batch_unread_queries: list[tuple[UUID, frozenset[UUID], frozenset[UUID]]] = field(
        default_factory=list
    )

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

    async def get_chat(self, chat_id: UUID, *, for_update: bool = False) -> Chat | None:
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

    async def count_unread_by_chat(
        self, user_id: UUID, chat_ids: Collection[UUID], excluded_author_ids: Collection[UUID]
    ) -> Mapping[UUID, int]:
        self.batch_unread_queries.append(
            (user_id, frozenset(chat_ids), frozenset(excluded_author_ids))
        )
        return {i: n for i, n in self.unread_by_chat.items() if i in chat_ids and n}

    async def move_read_marker(self, marker: ChatReadMarker) -> bool:
        key = (marker.chat_id, marker.user_id)
        stored = self.markers.get(key)
        if stored is not None and stored.last_read_created_at >= marker.last_read_created_at:
            return False
        self.markers[key] = marker
        return True

    async def list_chats_by_event_ids(self, event_ids: Collection[UUID]) -> Sequence[Chat]:
        return [chat for event_id, chat in self.chats.items() if event_id in event_ids]

    async def list_open_chats_with_author_messages(self, author_id: UUID) -> Sequence[Chat]:
        authored = {
            message.chat_id
            for message in self.messages
            if message.author_id == author_id
            and message.kind == MessageKind.USER
            and message.status == MessageStatus.SENT
        }
        return [
            chat
            for chat in self.chats.values()
            if chat.id in authored and chat.state == ChatState.OPEN and chat.frozen_at is None
        ]

    async def list_author_message_times_since(
        self, author_id: UUID, since: datetime
    ) -> Sequence[datetime]:
        return sorted(
            m.created_at
            for m in self.messages
            if m.author_id == author_id and m.kind == MessageKind.USER and m.created_at > since
        )

    async def close_due_chats(self, now: datetime, *, limit: int) -> Sequence[Chat]:
        due = sorted(
            (c for c in self.chats.values() if c.state == ChatState.OPEN and c.read_only_at <= now),
            key=lambda c: (c.read_only_at, c.id),
        )[:limit]
        closed = [replace(c, state=ChatState.READ_ONLY, read_only_since=now) for c in due]
        for chat in closed:
            self.chats[chat.event_id] = chat
        return closed

    async def delete_read_markers_of_user(self, user_id: UUID) -> int:
        keys = [key for key in self.markers if key[1] == user_id]
        for key in keys:
            del self.markers[key]
        return len(keys)


@dataclass
class FakeMembership:
    """`EventMembershipReader`: `going` holds the (event_id, user_id) pairs of going users."""

    going: set[tuple[UUID, UUID]] = field(default_factory=set)
    calls: list[tuple[UUID, UUID]] = field(default_factory=list)
    relation_reads: list[tuple[UUID, tuple[UUID, ...]]] = field(default_factory=list)

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        self.calls.append((event_id, user_id))
        return (event_id, user_id) in self.going

    async def get_viewer_relation(self, event_id: UUID, user_id: UUID) -> ViewerRelation:
        going = (event_id, user_id) in self.going
        return ViewerRelation.GOING if going else ViewerRelation.NONE

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        self.relation_reads.append((user_id, tuple(event_ids)))
        return {
            event_id: UserEventRelation(
                event_id=event_id,
                relation=ViewerRelation.GOING,
                participation_id=None,
                waitlist_position=None,
                confirmation=None,
            )
            for event_id in event_ids
            if (event_id, user_id) in self.going
        }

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
class FakeRealtimeStore:
    """`ChatRealtimeStore`: `retry_at` answers the send limit; a `fail_*` flag raises
    DEPENDENCY_UNAVAILABLE as Redis does; `log` records the call order."""

    retry_at: datetime | None = None
    present: set[UUID] = field(default_factory=set)
    connected: set[UUID] = field(default_factory=set)
    fail_rate: bool = False
    fail_presence: bool = False
    fail_publish: bool = False
    published: list[RealtimeFrame] = field(default_factory=list)
    rate_hits: list[UUID] = field(default_factory=list)
    log: list[str] = field(default_factory=list)

    async def hit_send_rate(
        self, author_id: UUID, *, now: datetime, limit: int, window: timedelta, pause: timedelta
    ) -> datetime | None:
        self.log.append("rate")
        if self.fail_rate:
            raise DependencyUnavailableError("redis")
        self.rate_hits.append(author_id)
        return self.retry_at

    async def list_present_user_ids(
        self, chat_id: UUID, user_ids: Collection[UUID], *, now: datetime
    ) -> frozenset[UUID]:
        self.log.append("presence")
        if self.fail_presence:
            raise DependencyUnavailableError("redis")
        return frozenset(user for user in user_ids if user in self.present)

    async def list_connected_user_ids(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        if self.fail_publish:
            raise DependencyUnavailableError("redis")
        return frozenset(user for user in user_ids if user in self.connected)

    async def publish(self, frames: Sequence[RealtimeFrame]) -> None:
        self.log.append("publish")
        if self.fail_publish:
            raise DependencyUnavailableError("redis")
        self.published.extend(frames)


@dataclass
class FakePeople:
    """`PersonReader` over a dict; records each `get_person_refs` call. With `answer_unknown`
    (the default) an id not in the dict is answered with a generated name; without it the id is
    missing from the answer, as for an erased account."""

    people: dict[UUID, PersonRefValue] = field(default_factory=dict)
    answer_unknown: bool = True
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
        if self.answer_unknown:
            for user_id in user_ids:
                if user_id not in self.people:
                    self.add(user_id, f"User {str(user_id)[:4]}")
        return {i: self.people[i] for i in user_ids if i in self.people}

    async def search_by_display_name(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[PersonRefValue], int]:
        raise AssertionError("not read by chats")


@dataclass
class FakeUnitOfWork:
    log: list[str]
    commits: int = 0

    async def commit(self) -> None:
        self.commits += 1
        self.log.append("commit")

    async def rollback(self) -> None:
        self.log.append("rollback")


@dataclass
class FakeCompletion:
    """`IdempotencyCompletion` that keeps the recorded response."""

    log: list[str]
    recorded: StoredResponse | None = None

    async def record(self, status_code: int, body: Any = None) -> StoredResponse:
        self.log.append("record")
        self.recorded = StoredResponse(status_code=status_code, body=body)
        return self.recorded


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
    stored: list[ChatMessage] = field(default_factory=list)  # read by `get_visible_message`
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

    async def get_visible_message(
        self, chat_id: UUID, message_id: UUID, *, excluded_author_ids: Collection[UUID]
    ) -> ChatMessage | None:
        """The PostgreSQL visibility rule over `stored`."""
        for message in self.stored:
            if message.id != message_id or message.chat_id != chat_id:
                continue
            if message.status == MessageStatus.HIDDEN_PENDING_REVIEW:
                return None
            if message.author_id is not None and message.author_id in excluded_author_ids:
                return None
            return message
        return None


@dataclass
class FakeSocketRegistry:
    """`ChatSocketRegistryStore` in memory: `sockets` per user, `presence` per chat;
    `fail` raises DEPENDENCY_UNAVAILABLE as Redis does."""

    sockets: dict[UUID, set[UUID]] = field(default_factory=dict)
    presence: dict[UUID, set[tuple[UUID, UUID]]] = field(default_factory=dict)
    fail: bool = False
    refreshed: list[tuple[UUID, UUID, frozenset[UUID], datetime]] = field(default_factory=list)

    def _check(self) -> None:
        if self.fail:
            raise DependencyUnavailableError("redis")

    async def register_socket(
        self,
        user_id: UUID,
        connection_id: UUID,
        *,
        now: datetime,
        live_until: datetime,
        limit: int,
    ) -> bool:
        self._check()
        held = self.sockets.setdefault(user_id, set())
        if connection_id not in held and len(held) >= limit:
            return False
        held.add(connection_id)
        return True

    async def refresh_socket(
        self,
        user_id: UUID,
        connection_id: UUID,
        chat_ids: Collection[UUID],
        *,
        now: datetime,
        live_until: datetime,
    ) -> None:
        self._check()
        self.sockets.setdefault(user_id, set()).add(connection_id)
        for chat_id in chat_ids:
            self.presence.setdefault(chat_id, set()).add((user_id, connection_id))
        self.refreshed.append((user_id, connection_id, frozenset(chat_ids), live_until))

    async def remove_presence(self, chat_id: UUID, user_id: UUID, connection_id: UUID) -> None:
        self._check()
        self.presence.get(chat_id, set()).discard((user_id, connection_id))

    async def remove_user_presence(self, chat_id: UUID, user_id: UUID) -> None:
        self._check()
        entries = self.presence.get(chat_id, set())
        for entry in [entry for entry in entries if entry[0] == user_id]:
            entries.discard(entry)

    async def unregister_socket(
        self, user_id: UUID, connection_id: UUID, chat_ids: Collection[UUID]
    ) -> None:
        self._check()
        self.sockets.get(user_id, set()).discard(connection_id)
        for chat_id in chat_ids:
            self.presence.get(chat_id, set()).discard((user_id, connection_id))


@dataclass
class FakeAccessTokens:
    """`AccessTokenService`: `claims` by token; `errors` by token raise that error."""

    claims: dict[str, AccessTokenClaims] = field(default_factory=dict)
    errors: dict[str, Exception] = field(default_factory=dict)

    def add(self, token: str, user_id: UUID, **overrides: Any) -> AccessTokenClaims:
        values: dict[str, Any] = {
            "user_id": user_id,
            "session_id": uuid4(),
            "kind": "app",
            "role": "user",
            "scope": "full",
            "status": "active",
            "expires_at": NOW + timedelta(minutes=15),
            **overrides,
        }
        claims = AccessTokenClaims(**values)
        self.claims[token] = claims
        return claims

    async def validate(self, token: str) -> AccessTokenClaims:
        if token in self.errors:
            raise self.errors[token]
        if token not in self.claims:
            raise ApplicationError("INVALID_TOKEN")
        return self.claims[token]


@dataclass
class InMemoryMessageModerationRepository:
    """`MessageModerationRepository` over a dict of messages and their moderation columns. A
    message is served with `text = None` once removed, as the SQL does."""

    messages: dict[UUID, ChatMessage] = field(default_factory=dict)
    moderation: dict[UUID, MessageModeration] = field(default_factory=dict)
    locked: list[UUID] = field(default_factory=list)
    thread: list[ChatMessage] = field(default_factory=list)  # what `list_thread` answers
    thread_queries: list[tuple[UUID, UUID, int, int]] = field(default_factory=list)

    def add(self, message: ChatMessage) -> ChatMessage:
        self.messages[message.id] = message
        self.moderation[message.id] = MessageModeration(
            status=message.status,
            hidden_at=None,
            moderation_case_id=None,
            removed_at=None,
            removed_by_staff_id=None,
        )
        return message

    async def get_message(
        self, message_id: UUID, *, for_update: bool = False
    ) -> ChatMessage | None:
        if for_update:
            self.locked.append(message_id)
        message = self.messages.get(message_id)
        if message is None or message.status != MessageStatus.REMOVED_BY_MODERATOR:
            return message
        return replace(message, text=None)

    async def get_moderation(self, message_id: UUID) -> MessageModeration | None:
        return self.moderation.get(message_id)

    async def write_moderation(self, message_id: UUID, moderation: MessageModeration) -> None:
        self.moderation[message_id] = moderation
        self.messages[message_id] = replace(self.messages[message_id], status=moderation.status)

    async def list_thread(
        self, chat_id: UUID, around: ChatMessage, *, before: int, after: int
    ) -> Sequence[ChatMessage]:
        self.thread_queries.append((chat_id, around.id, before, after))
        return self.thread


@dataclass
class FakeAccounts:
    """`AccountReader`: `roles` gives a user's role; an unknown user has no account; `erased`
    holds the erased ids. Chats reads `get_account_summary` (the staff view of a message target)
    and `filter_erased` (the read-marker guard)."""

    roles: dict[UUID, AccountRole] = field(default_factory=dict)
    erased: set[UUID] = field(default_factory=set)

    async def get_account_summary(self, user_id: UUID) -> AccountSummary | None:
        role = self.roles.get(user_id)
        if role is None:
            return None
        return AccountSummary(
            user_id=user_id,
            role=role,
            status="active",
            status_until=None,
            status_reason_code=None,
            appeal_decision_id=None,
            deletion_due_on=None,
            authorization_version=1,
        )

    async def get_account_summaries(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, AccountSummary]:
        raise AssertionError("not read by chats")

    async def get_languages(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, Literal["ru", "kk", "en"]]:
        raise AssertionError("not read by chats")

    async def get_notification_profiles(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, NotificationProfile]:
        raise AssertionError("not read by chats")

    async def list_active_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        raise AssertionError("not read by chats")

    async def list_staff_user_ids(self, roles: Collection[StaffRole]) -> Sequence[UUID]:
        raise AssertionError("not read by chats")

    async def filter_erased(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        return frozenset(user_ids) & frozenset(self.erased)


@dataclass
class AfterCommitRecorder:
    """The `after_commit` hook of a use case: callbacks wait until `commit()` runs them, as
    `SqlAlchemyUnitOfWork.commit` does after a successful commit."""

    callbacks: list[Callable[[], Awaitable[None]]] = field(default_factory=list)

    def __call__(self, callback: Callable[[], Awaitable[None]]) -> None:
        self.callbacks.append(callback)

    async def commit(self) -> None:
        pending, self.callbacks = self.callbacks, []
        for callback in pending:
            await callback()
