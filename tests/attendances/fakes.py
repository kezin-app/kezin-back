"""In-memory doubles of the attendances tests (attendances-design.md "Interim and test doubles").
They implement the full Protocols; they are test code, never adapters in `app/`."""

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.event_facts import EventFacts, EventViewerSummary
from app.common.contracts.event_join_rights import JoinRight
from app.common.contracts.event_membership import (
    EventParticipationCounts,
    JoinAvailability,
    ParticipantFact,
    UserActiveParticipationCounts,
    UserEventRelation,
    ViewerRelation,
)
from app.common.contracts.people import PersonRefValue
from app.common.contracts.scanner_join import (
    ScannerJoinCheck,
    ScannerJoinRefusal,
    ScannerJoinRefused,
)
from app.common.events.envelope import DomainEvent, EventEnvelope
from app.common.events.jobs import JobRequest
from app.modules.attendances.domain.entities import (
    AttendanceEventState,
    AttendanceRecord,
    CorrectionLogEntry,
    LoggedCorrection,
)
from app.modules.attendances.domain.enums import AttendanceMethod

EventState = Literal["draft", "under_review", "published", "hidden", "cancelled", "completed"]


def make_event_facts(
    *,
    event_id: UUID | None = None,
    organizer_id: UUID | None = None,
    state: EventState = "published",
    start_at: datetime | None = None,
    duration: timedelta = timedelta(hours=2),
    cancelled_at: datetime | None = None,
    ever_published: bool = True,
    type: Literal["public", "private"] = "public",
) -> EventFacts:
    start = start_at or datetime(2027, 3, 1, 15, 0, tzinfo=UTC)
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
        first_published_at=start - timedelta(days=3) if ever_published else None,
        last_material_change_at=None,
        review_round=0,
    )


class FakeEventReader:
    """`EventReader` double. `after_first_read` replaces the event after the first `get_event`,
    to stand for an edit committed between two reads."""

    def __init__(self, *events: EventFacts) -> None:
        self.events: dict[UUID, EventFacts] = {event.event_id: event for event in events}
        self.after_first_read: EventFacts | None = None
        self.reads = 0

    def add(self, event: EventFacts) -> EventFacts:
        self.events[event.event_id] = event
        return event

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        self.reads += 1
        found = self.events.get(event_id)
        if self.after_first_read is not None and self.reads == 1:
            self.events[self.after_first_read.event_id] = self.after_first_read
        return found

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        return {i: self.events[i] for i in event_ids if i in self.events}

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        return []

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        return {}

    async def list_recommended_event_ids(
        self, city_id: UUID, category_ids: Sequence[UUID], starting_after: datetime, limit: int
    ) -> Sequence[UUID]:
        return []


class RecordingOutbox:
    """`EventOutbox` double that keeps the job requests and the emitted events."""

    def __init__(self) -> None:
        self.requests: list[JobRequest] = []
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> EventEnvelope:
        self.events.append(event)
        return EventEnvelope(
            outbox_id=uuid4(),
            name=event.name,
            version=event.version,
            occurred_at=datetime.now(UTC),
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            aggregate_seq=len(self.events),
            payload=dict(event.payload),
        )

    async def request_job(self, request: JobRequest) -> UUID:
        self.requests.append(request)
        return uuid4()


class InMemoryEventStateRepository:
    """`AttendanceEventStateRepository` double; `locked` lists the rows read `for_update`."""

    def __init__(self) -> None:
        self.rows: dict[UUID, AttendanceEventState] = {}
        self.locked: list[UUID] = []

    async def insert_if_absent(
        self,
        *,
        event_id: UUID,
        organizer_id: UUID,
        start_at: datetime,
        end_at: datetime,
        now: datetime,
    ) -> bool:
        if event_id in self.rows:
            return False
        self.rows[event_id] = AttendanceEventState(
            event_id=event_id,
            organizer_id=organizer_id,
            start_at=start_at,
            end_at=end_at,
            qr_key_version=1,
            recording_status=RecordingStatus.PENDING,
            confirmations_count=None,
            author_record_created_at=None,
            evaluated_at=None,
            cancelled_at=None,
            updated_at=now,
        )
        return True

    async def get(self, event_id: UUID, *, for_update: bool = False) -> AttendanceEventState | None:
        if for_update:
            self.locked.append(event_id)
        return self.rows.get(event_id)

    async def set_times(
        self, event_id: UUID, *, start_at: datetime, end_at: datetime, now: datetime
    ) -> None:
        self.rows[event_id] = replace(
            self.rows[event_id], start_at=start_at, end_at=end_at, updated_at=now
        )

    async def set_cancelled(self, event_id: UUID, *, cancelled_at: datetime, now: datetime) -> None:
        row = self.rows[event_id]
        if row.cancelled_at is None:
            self.rows[event_id] = replace(row, cancelled_at=cancelled_at, updated_at=now)

    async def mark_author_record_created(self, event_id: UUID, *, now: datetime) -> None:
        row = self.rows[event_id]
        if row.author_record_created_at is None:
            self.rows[event_id] = replace(row, author_record_created_at=now, updated_at=now)

    async def mark_evaluated(
        self,
        event_id: UUID,
        *,
        recording_status: RecordingStatus,
        confirmations_count: int,
        now: datetime,
    ) -> None:
        row = self.rows[event_id]
        if row.evaluated_at is None:
            self.rows[event_id] = replace(
                row,
                recording_status=recording_status,
                confirmations_count=confirmations_count,
                evaluated_at=now,
                updated_at=now,
            )

    async def set_recording_status(
        self, event_id: UUID, *, recording_status: RecordingStatus, now: datetime
    ) -> None:
        self.rows[event_id] = replace(
            self.rows[event_id], recording_status=recording_status, updated_at=now
        )

    async def list_author_record_due(
        self, *, start_from: datetime, start_to: datetime, limit: int
    ) -> Sequence[UUID]:
        due = [
            row
            for row in self.rows.values()
            if row.cancelled_at is None
            and row.author_record_created_at is None
            and start_from <= row.start_at <= start_to
        ]
        return [row.event_id for row in sorted(due, key=lambda r: r.start_at)][:limit]

    async def list_evaluation_due(
        self, *, end_from: datetime, end_to: datetime, limit: int
    ) -> Sequence[UUID]:
        due = [
            row
            for row in self.rows.values()
            if row.cancelled_at is None
            and row.evaluated_at is None
            and end_from <= row.end_at <= end_to
        ]
        return [row.event_id for row in sorted(due, key=lambda r: r.end_at)][:limit]


class FakeMembershipReader:
    """`EventMembershipReader` double: going user ids and the other relations per event."""

    def __init__(self) -> None:
        self.going: dict[UUID, list[UUID]] = {}
        self.relations: dict[tuple[UUID, UUID], ViewerRelation] = {}
        self.confirmations: dict[UUID, int] = {}

    def join(self, event_id: UUID, *user_ids: UUID) -> None:
        self.going.setdefault(event_id, []).extend(user_ids)

    def _relation(self, event_id: UUID, user_id: UUID) -> ViewerRelation:
        if user_id in self.going.get(event_id, []):
            return ViewerRelation.GOING
        return self.relations.get((event_id, user_id), ViewerRelation.NONE)

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        return user_id in self.going.get(event_id, [])

    async def get_viewer_relation(self, event_id: UUID, user_id: UUID) -> ViewerRelation:
        return self._relation(event_id, user_id)

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        return {
            event_id: UserEventRelation(
                event_id=event_id,
                relation=self._relation(event_id, user_id),
                participation_id=None,
                waitlist_position=None,
                confirmation=None,
            )
            for event_id in event_ids
        }

    async def list_joined_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return list(self.going.get(event_id, []))

    async def list_waitlisted_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return []

    async def list_participants(self, event_id: UUID) -> Sequence[ParticipantFact]:
        return []

    async def count_joined(self, event_id: UUID) -> int:
        return len(self.going.get(event_id, []))

    async def count_confirmations(self, event_id: UUID) -> int:
        return self.confirmations.get(event_id, 0)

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


class FakeBlockReader:
    """`BlockReader` double: `pairs` holds (blocker, blocked)."""

    def __init__(self) -> None:
        self.pairs: set[tuple[UUID, UUID]] = set()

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


def make_record(
    *,
    event_id: UUID,
    user_id: UUID,
    methods: frozenset[AttendanceMethod] = frozenset({AttendanceMethod.QR}),
    is_author: bool = False,
    created_at: datetime | None = None,
    removed_at: datetime | None = None,
    created_by: UUID | None = None,
) -> AttendanceRecord:
    at = created_at or datetime(2027, 3, 1, 15, 5, tzinfo=UTC)
    return AttendanceRecord(
        id=uuid4(),
        event_id=event_id,
        user_id=user_id,
        is_author=is_author,
        methods=methods,
        created_at=at,
        created_by=created_by or user_id,
        removed_at=removed_at,
        updated_at=at,
    )


class InMemoryRecordRepository:
    """`AttendanceRecordRepository` double."""

    def __init__(self, *records: AttendanceRecord) -> None:
        self.records: list[AttendanceRecord] = list(records)
        self.logs: list[CorrectionLogEntry] = []
        self.log_ids: list[UUID] = []

    def add(self, record: AttendanceRecord) -> AttendanceRecord:
        self.records.append(record)
        return record

    async def get_active(self, event_id: UUID, user_id: UUID) -> AttendanceRecord | None:
        return next(
            (
                r
                for r in self.records
                if r.event_id == event_id and r.user_id == user_id and r.removed_at is None
            ),
            None,
        )

    async def count_active(self, event_id: UUID, *, include_author: bool) -> int:
        return sum(
            1
            for r in self.records
            if r.event_id == event_id
            and r.removed_at is None
            and (include_author or not r.is_author)
        )

    async def insert_record(
        self,
        *,
        event_id: UUID,
        user_id: UUID,
        method: AttendanceMethod,
        created_by: UUID,
        now: datetime,
    ) -> AttendanceRecord | None:
        if await self.get_active(event_id, user_id) is not None:
            return None
        return self.add(
            make_record(
                event_id=event_id,
                user_id=user_id,
                methods=frozenset({method}),
                created_at=now,
                created_by=created_by,
            )
        )

    async def remove_record(self, record_id: UUID, *, now: datetime) -> AttendanceRecord | None:
        index = next(
            (i for i, r in enumerate(self.records) if r.id == record_id and r.removed_at is None),
            None,
        )
        if index is None:
            return None
        removed = replace(self.records[index], removed_at=now, updated_at=now)
        self.records[index] = removed
        return removed

    async def list_active(self, event_id: UUID) -> Sequence[AttendanceRecord]:
        return sorted(
            (r for r in self.records if r.event_id == event_id and r.removed_at is None),
            key=lambda r: r.user_id,
        )

    async def add_method(
        self, record_id: UUID, *, method: AttendanceMethod, now: datetime
    ) -> AttendanceRecord:
        index = next(i for i, r in enumerate(self.records) if r.id == record_id)
        merged = replace(
            self.records[index], methods=self.records[index].methods | {method}, updated_at=now
        )
        self.records[index] = merged
        return merged

    async def insert_author_record(
        self, *, event_id: UUID, organizer_id: UUID, now: datetime
    ) -> UUID | None:
        if await self.get_active(event_id, organizer_id) is not None:
            return None
        record = make_record(
            event_id=event_id,
            user_id=organizer_id,
            methods=frozenset({AttendanceMethod.AUTHOR}),
            is_author=True,
            created_at=now,
        )
        return self.add(record).id

    async def add_correction_log(self, entry: CorrectionLogEntry) -> None:
        self.logs.append(entry)
        self.log_ids.append(uuid4())

    async def list_correction_logs(self, event_id: UUID) -> Sequence[LoggedCorrection]:
        return [
            LoggedCorrection(id=log_id, entry=entry)
            for log_id, entry in sorted(
                zip(self.log_ids, self.logs, strict=True),
                key=lambda pair: (pair[1].created_at, list(AttendanceMethod).index(pair[1].method)),
            )
            if entry.event_id == event_id
        ]

    async def list_participant_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return sorted(
            r.user_id
            for r in self.records
            if r.event_id == event_id and r.removed_at is None and not r.is_author
        )


class FakeScannerJoinService:
    """`ScannerJoinService` double. `refusal` refuses both calls; `on_join` runs inside
    `join_and_confirm` on the caller's session before it answers (to write, then refuse)."""

    def __init__(self) -> None:
        self.refusal: ScannerJoinRefusal | None = None
        self.on_join: Callable[[AsyncSession], Awaitable[None]] | None = None
        self.checks: list[tuple[UUID, UUID]] = []
        self.joins: list[tuple[UUID, UUID]] = []

    async def check(self, event_id: UUID, user_id: UUID) -> ScannerJoinCheck:
        self.checks.append((event_id, user_id))
        return ScannerJoinCheck(eligible=self.refusal is None, refusal=self.refusal)

    async def join_and_confirm(self, session: AsyncSession, event_id: UUID, user_id: UUID) -> UUID:
        self.joins.append((event_id, user_id))
        if self.on_join is not None:
            await self.on_join(session)
        if self.refusal is not None:
            raise ScannerJoinRefused(self.refusal)
        return uuid4()


class FakeJoinRightReader:
    """`EventJoinRightReader` double: `granted` holds (event_id, user_id) with a private link."""

    def __init__(self) -> None:
        self.granted: set[tuple[UUID, UUID]] = set()

    async def get_join_right(self, event_id: UUID, user_id: UUID) -> JoinRight:
        if (event_id, user_id) in self.granted:
            return JoinRight(granted=True, via="private_link")
        return JoinRight(granted=False, via=None)


class FakePersonReader:
    """`PersonReader` double: `names` maps a user id to a display name; unknown ids are absent."""

    def __init__(self) -> None:
        self.names: dict[UUID, str] = {}

    def name(self, user_id: UUID, display_name: str) -> UUID:
        self.names[user_id] = display_name
        return user_id

    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        return {
            user_id: PersonRefValue(
                user_id=user_id,
                display_name=self.names[user_id],
                avatar=None,
                is_deleted=False,
                is_commercial=False,
            )
            for user_id in user_ids
            if user_id in self.names
        }

    async def search_by_display_name(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[PersonRefValue], int]:
        return [], 0
