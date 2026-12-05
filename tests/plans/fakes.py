"""In-memory doubles of the plans tests (plans-design.md: `EventReader` and
`EventMembershipReader` keep their interim or real adapters in production; tests use doubles of
the full Protocols). They are test code, never adapters in `app/`. Later plans stories extend them
here rather than writing their own."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from app.common.contracts.accounts import (
    AccountSummary,
    NotificationProfile,
    StaffRole,
)
from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.chat_unread import ChatState, ChatUnreadInfo
from app.common.contracts.event_facts import EventFacts, EventViewerSummary
from app.common.contracts.event_membership import (
    EventParticipationCounts,
    JoinAvailability,
    ParticipantFact,
    UserActiveParticipationCounts,
    UserEventRelation,
    ViewerRelation,
)
from app.common.events.envelope import DomainEvent, EventEnvelope
from app.common.events.jobs import JobRequest
from app.modules.plans.domain.entities import PlanItem, PlanReminder
from app.modules.plans.domain.enums import (
    PlanItemRelation,
    PlanItemRole,
    PlanSection,
    ReminderKind,
    ReminderStatus,
)
from app.modules.plans.domain.rules.sections import is_listed_in_past, section_of

EventState = Literal["draft", "under_review", "published", "hidden", "cancelled", "completed"]
NOW = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)


def make_event_facts(
    *,
    event_id: UUID | None = None,
    organizer_id: UUID | None = None,
    state: EventState = "published",
    start_at: datetime | None = None,
    duration: timedelta = timedelta(hours=2),
    cancelled_at: datetime | None = None,
    type: Literal["public", "private"] = "public",
) -> EventFacts:
    start = start_at or NOW + timedelta(days=2)
    return EventFacts(
        event_id=event_id or uuid4(),
        organizer_id=organizer_id or uuid4(),
        type=type,
        state=state,
        title="Board games night",
        category_id=uuid4(),
        city_id=uuid4(),
        start_at=start,
        end_at=start + duration,
        capacity=10,
        join_policy="open",
        restriction=None,
        place_id=None,
        place_name=None,
        location_text="Fictional street 1",
        location_lat=43.2,
        location_lng=76.9,
        meeting_point_text=None,
        cover_media_id=None,
        cancelled_at=cancelled_at,
        first_published_at=start - timedelta(days=3) if state != "draft" else None,
        last_material_change_at=None,
        review_round=0,
    )


def make_plan_item(
    *,
    user_id: UUID | None = None,
    event_id: UUID | None = None,
    role: PlanItemRole = PlanItemRole.PARTICIPANT,
    relation: PlanItemRelation = PlanItemRelation.GOING,
    participation_id: UUID | None = None,
    start_at: datetime | None = None,
    duration: timedelta = timedelta(hours=2),
    cancelled_at: datetime | None = None,
    source_aggregate_seq: int = 1,
    updated_at: datetime = NOW,
) -> PlanItem:
    start = start_at or NOW + timedelta(days=2)
    return PlanItem(
        id=uuid4(),
        user_id=user_id or uuid4(),
        event_id=event_id or uuid4(),
        role=role,
        relation=relation,
        participation_id=participation_id,
        start_at=start,
        end_at=start + duration,
        cancelled_at=cancelled_at,
        source_aggregate_seq=source_aggregate_seq,
        updated_at=updated_at,
    )


class FakeEventReader:
    """`EventReader` double over a dict of events; `summaries` is what `get_viewer_summaries`
    returns for any viewer."""

    def __init__(self, *events: EventFacts) -> None:
        self.events: dict[UUID, EventFacts] = {event.event_id: event for event in events}
        self.summaries: dict[UUID, EventViewerSummary] = {}

    def add(self, event: EventFacts) -> EventFacts:
        self.events[event.event_id] = event
        return event

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        return self.events.get(event_id)

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        return {i: self.events[i] for i in event_ids if i in self.events}

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        return [
            event.event_id
            for event in self.events.values()
            if event.organizer_id == organizer_id and event.state == "published"
        ]

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        return {i: self.summaries[i] for i in event_ids if i in self.summaries}

    async def list_recommended_event_ids(
        self, city_id: UUID, category_ids: Sequence[UUID], starting_after: datetime, limit: int
    ) -> Sequence[UUID]:
        return []


class FakeMembershipReader:
    """`EventMembershipReader` double: `relations` holds the full relation per (event, user)."""

    def __init__(self) -> None:
        self.relations: dict[tuple[UUID, UUID], UserEventRelation] = {}

    def set_relation(
        self,
        event_id: UUID,
        user_id: UUID,
        relation: ViewerRelation,
        *,
        participation_id: UUID | None = None,
        waitlist_position: int | None = None,
    ) -> None:
        self.relations[(event_id, user_id)] = UserEventRelation(
            event_id=event_id,
            relation=relation,
            participation_id=participation_id,
            waitlist_position=waitlist_position,
            confirmation=None,
        )

    def _relation(self, event_id: UUID, user_id: UUID) -> UserEventRelation:
        return self.relations.get(
            (event_id, user_id),
            UserEventRelation(
                event_id=event_id,
                relation=ViewerRelation.NONE,
                participation_id=None,
                waitlist_position=None,
                confirmation=None,
            ),
        )

    def _users(self, event_id: UUID, relation: ViewerRelation) -> list[UUID]:
        return [
            user_id
            for (event, user_id), value in self.relations.items()
            if event == event_id and value.relation == relation
        ]

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        return self._relation(event_id, user_id).relation == ViewerRelation.GOING

    async def get_viewer_relation(self, event_id: UUID, user_id: UUID) -> ViewerRelation:
        return self._relation(event_id, user_id).relation

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        return {event_id: self._relation(event_id, user_id) for event_id in event_ids}

    async def list_joined_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return self._users(event_id, ViewerRelation.GOING)

    async def list_waitlisted_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return self._users(event_id, ViewerRelation.WAITLISTED)

    async def list_participants(self, event_id: UUID) -> Sequence[ParticipantFact]:
        return []

    async def count_joined(self, event_id: UUID) -> int:
        return len(self._users(event_id, ViewerRelation.GOING))

    async def count_confirmations(self, event_id: UUID) -> int:
        return 0

    async def get_counts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventParticipationCounts]:
        return {}

    async def count_user_active(self, user_id: UUID) -> UserActiveParticipationCounts:
        return UserActiveParticipationCounts(going_count=0, waitlist_count=0, pending_count=0)

    async def get_going_counts_at_start(self, event_ids: Sequence[UUID]) -> Mapping[UUID, int]:
        return {}

    async def get_join_availability(
        self, event_ids: Sequence[UUID], viewer_id: UUID
    ) -> Mapping[UUID, JoinAvailability]:
        return {}


class FakeAccountReader:
    """`AccountReader` double: plans only needs the erasure tombstone (`filter_erased`, AD-4);
    `erased` holds the ids whose status is deleted."""

    def __init__(self) -> None:
        self.erased: set[UUID] = set()

    async def get_account_summary(self, user_id: UUID) -> AccountSummary | None:
        return None

    async def get_account_summaries(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, AccountSummary]:
        return {}

    async def get_languages(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, Literal["ru", "kk", "en"]]:
        return {user_id: "ru" for user_id in user_ids}

    async def get_notification_profiles(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, NotificationProfile]:
        return {}

    async def list_active_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        return []

    async def list_staff_user_ids(self, roles: Collection[StaffRole]) -> Sequence[UUID]:
        return []

    async def filter_erased(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        return frozenset(user_id for user_id in user_ids if user_id in self.erased)


class RecordingOutbox:
    """`EventOutbox` double that keeps the emitted events and the job requests."""

    def __init__(self) -> None:
        self.events: list[DomainEvent] = []
        self.requests: list[JobRequest] = []

    async def emit(self, event: DomainEvent) -> EventEnvelope:
        self.events.append(event)
        return EventEnvelope(
            outbox_id=uuid4(),
            name=event.name,
            version=event.version,
            occurred_at=NOW,
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            aggregate_seq=len(self.events),
            payload=event.payload,
        )

    async def request_job(self, request: JobRequest) -> UUID:
        self.requests.append(request)
        return uuid4()


class InMemoryPlanItemRepository:
    """`PlanItemRepository` double keyed by (user_id, event_id, role); `upsert` keeps the id of
    an existing row as the real repository does."""

    def __init__(self, *items: PlanItem) -> None:
        self.rows: dict[tuple[UUID, UUID, PlanItemRole], PlanItem] = {
            (item.user_id, item.event_id, item.role): item for item in items
        }
        self.locked: list[tuple[UUID, UUID, PlanItemRole]] = []
        self.event_locks: list[UUID] = []

    async def get(
        self, user_id: UUID, event_id: UUID, role: PlanItemRole, *, for_update: bool = False
    ) -> PlanItem | None:
        key = (user_id, event_id, role)
        if for_update:
            self.locked.append(key)
        return self.rows.get(key)

    async def upsert(self, item: PlanItem) -> None:
        key = (item.user_id, item.event_id, item.role)
        existing = self.rows.get(key)
        self.rows[key] = item if existing is None else replace(item, id=existing.id)

    async def delete(self, user_id: UUID, event_id: UUID, role: PlanItemRole) -> bool:
        return self.rows.pop((user_id, event_id, role), None) is not None

    async def list_by_event(self, event_id: UUID) -> Sequence[PlanItem]:
        return sorted(
            (item for item in self.rows.values() if item.event_id == event_id),
            key=lambda item: (str(item.user_id), item.role.value),
        )

    # Story 18-3: organizer-side projection and erasure cleanup.

    async def lock_event_items(self, event_id: UUID) -> None:
        self.event_locks.append(event_id)

    async def refresh_times_by_event(
        self, event_id: UUID, start_at: datetime, end_at: datetime, updated_at: datetime
    ) -> int:
        changed = 0
        for key, item in list(self.rows.items()):
            if item.event_id == event_id and (item.start_at, item.end_at) != (start_at, end_at):
                self.rows[key] = replace(
                    item, start_at=start_at, end_at=end_at, updated_at=updated_at
                )
                changed += 1
        return changed

    async def mark_cancelled_by_event(
        self, event_id: UUID, cancelled_at: datetime, updated_at: datetime
    ) -> int:
        changed = 0
        for key, item in list(self.rows.items()):
            if item.event_id == event_id and item.cancelled_at is None:
                self.rows[key] = replace(item, cancelled_at=cancelled_at, updated_at=updated_at)
                changed += 1
        return changed

    async def delete_by_user(self, user_id: UUID) -> int:
        keys = [key for key, item in self.rows.items() if item.user_id == user_id]
        for key in keys:
            del self.rows[key]
        return len(keys)

    # Story 18-4: the My events list.

    async def list_for_user(
        self,
        user_id: UUID,
        section: PlanSection,
        now: datetime,
        *,
        descending: bool,
        offset: int,
        limit: int,
    ) -> tuple[Sequence[PlanItem], int]:
        matching = [
            item
            for item in self.rows.values()
            if item.user_id == user_id
            and section_of(
                now, start_at=item.start_at, end_at=item.end_at, cancelled_at=item.cancelled_at
            )
            is section
            and (section is PlanSection.UPCOMING or is_listed_in_past(item.role, item.relation))
        ]
        matching.sort(
            key=lambda item: (item.start_at, str(item.event_id), item.role.value),
            reverse=descending,
        )
        return matching[offset : offset + limit], len(matching)

    # Story 18-7: the My events tab badge.

    async def list_all_for_user(self, user_id: UUID) -> Sequence[PlanItem]:
        return [item for item in self.rows.values() if item.user_id == user_id]


class FakeAttendanceRecordReader:
    """`AttendanceRecordReader` double: `statuses` per event (missing = pending) and `records`,
    the (user, event) pairs with a participant record. `calls` counts each method's calls."""

    def __init__(self) -> None:
        self.statuses: dict[UUID, RecordingStatus] = {}
        self.records: set[tuple[UUID, UUID]] = set()
        self.calls: list[tuple[str, tuple[UUID, ...]]] = []

    async def has_participant_record(self, event_id: UUID) -> bool:
        return any(event == event_id for _, event in self.records)

    async def get_recording_statuses(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, RecordingStatus]:
        self.calls.append(("get_recording_statuses", tuple(event_ids)))
        return {i: self.statuses.get(i, RecordingStatus.PENDING) for i in event_ids}

    async def get_user_records(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, bool]:
        self.calls.append(("get_user_records", tuple(event_ids)))
        return {i: (user_id, i) in self.records for i in event_ids}


class FakeChatUnreadReader:
    """`ChatUnreadReader` double: `chats` holds the chat of an event; `calls` keeps the event ids
    of every call."""

    def __init__(self) -> None:
        self.chats: dict[UUID, ChatUnreadInfo] = {}
        self.calls: list[tuple[UUID, ...]] = []

    def add(
        self, event_id: UUID, *, unread: int = 0, state: ChatState = ChatState.OPEN
    ) -> ChatUnreadInfo:
        info = ChatUnreadInfo(event_id=event_id, chat_id=uuid4(), state=state, unread_count=unread)
        self.chats[event_id] = info
        return info

    async def get_unread(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, ChatUnreadInfo]:
        self.calls.append(tuple(event_ids))
        return {i: self.chats[i] for i in event_ids if i in self.chats}


# Story 18-5: reminder scheduling.


def make_reminder(
    *,
    user_id: UUID | None = None,
    event_id: UUID | None = None,
    kind: ReminderKind = ReminderKind.R24,
    fire_at: datetime | None = None,
    status: ReminderStatus = ReminderStatus.SCHEDULED,
    created_at: datetime = NOW,
) -> PlanReminder:
    return PlanReminder(
        id=uuid4(),
        user_id=user_id or uuid4(),
        event_id=event_id or uuid4(),
        kind=kind,
        fire_at=fire_at or NOW + timedelta(days=1),
        status=status,
        job_id=None,
        rescheduled_at=None,
        sent_at=NOW if status is ReminderStatus.SENT else None,
        cancelled_at=NOW if status is ReminderStatus.CANCELLED else None,
        created_at=created_at,
    )


class InMemoryPlanReminderRepository:
    """`PlanReminderRepository` double keyed by id; `locked` records the (user, event) pairs read
    for update."""

    def __init__(self, *reminders: PlanReminder) -> None:
        self.rows: dict[UUID, PlanReminder] = {reminder.id: reminder for reminder in reminders}
        self.locked: list[tuple[UUID, UUID]] = []

    def of(self, user_id: UUID, event_id: UUID) -> list[PlanReminder]:
        return [
            row for row in self.rows.values() if (row.user_id, row.event_id) == (user_id, event_id)
        ]

    async def list_by_user_event(
        self, user_id: UUID, event_id: UUID, *, for_update: bool = False
    ) -> Sequence[PlanReminder]:
        if for_update:
            self.locked.append((user_id, event_id))
        return sorted(self.of(user_id, event_id), key=lambda row: (row.created_at, str(row.id)))

    async def add(self, reminder: PlanReminder) -> None:
        if any(
            row.status is ReminderStatus.SCHEDULED
            and reminder.status is ReminderStatus.SCHEDULED
            and (row.user_id, row.event_id, row.kind)
            == (reminder.user_id, reminder.event_id, reminder.kind)
            for row in self.rows.values()
        ):
            raise AssertionError("a second scheduled reminder of one user, event and kind")
        self.rows[reminder.id] = reminder

    async def reschedule(
        self, reminder_id: UUID, fire_at: datetime, rescheduled_at: datetime
    ) -> bool:
        row = self.rows.get(reminder_id)
        if row is None or row.status is not ReminderStatus.SCHEDULED:
            return False
        self.rows[reminder_id] = replace(row, fire_at=fire_at, rescheduled_at=rescheduled_at)
        return True

    async def cancel(self, reminder_ids: Sequence[UUID], cancelled_at: datetime) -> int:
        changed = 0
        for reminder_id in reminder_ids:
            row = self.rows.get(reminder_id)
            if row is not None and row.status is ReminderStatus.SCHEDULED:
                self.rows[reminder_id] = replace(
                    row, status=ReminderStatus.CANCELLED, cancelled_at=cancelled_at
                )
                changed += 1
        return changed

    async def cancel_by_event(self, event_id: UUID, cancelled_at: datetime) -> int:
        return await self.cancel(
            [row.id for row in self.rows.values() if row.event_id == event_id], cancelled_at
        )

    async def delete_by_user(self, user_id: UUID) -> int:
        ids = [row.id for row in self.rows.values() if row.user_id == user_id]
        for reminder_id in ids:
            del self.rows[reminder_id]
        return len(ids)

    # Story 18-6: the send job and the sweep.

    async def get(self, reminder_id: UUID, *, for_update: bool = False) -> PlanReminder | None:
        row = self.rows.get(reminder_id)
        if for_update and row is not None:
            self.locked.append((row.user_id, row.event_id))
        return row

    async def mark_sent(self, reminder_id: UUID, sent_at: datetime) -> bool:
        row = self.rows.get(reminder_id)
        if row is None or row.status is not ReminderStatus.SCHEDULED:
            return False
        self.rows[reminder_id] = replace(row, status=ReminderStatus.SENT, sent_at=sent_at)
        return True

    async def cancel_overdue(self, fire_before: datetime, cancelled_at: datetime) -> int:
        return await self.cancel(
            [row.id for row in self.rows.values() if row.fire_at < fire_before], cancelled_at
        )

    async def list_due(self, now: datetime, limit: int) -> Sequence[PlanReminder]:
        due = [
            row
            for row in self.rows.values()
            if row.status is ReminderStatus.SCHEDULED and row.fire_at <= now
        ]
        return sorted(due, key=lambda row: (row.fire_at, str(row.id)))[:limit]
