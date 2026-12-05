"""In-memory doubles of the attendances tests (attendances-design.md "Interim and test doubles").
They implement the full Protocols; they are test code, never adapters in `app/`."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Literal, NoReturn
from uuid import UUID, uuid4

from app.common.contracts.attendance_records import RecordingStatus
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
from app.modules.attendances.domain.entities import AttendanceEventState, CorrectionLogEntry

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
) -> EventFacts:
    start = start_at or datetime(2027, 3, 1, 15, 0, tzinfo=UTC)
    return EventFacts(
        event_id=event_id or uuid4(),
        organizer_id=organizer_id or uuid4(),
        type="public",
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


class InMemoryAttendanceRecordRepository:
    """`AttendanceRecordRepository` double: active records as (event_id, user_id) → is_author."""

    def __init__(self) -> None:
        self.active: dict[tuple[UUID, UUID], bool] = {}
        self.record_ids: dict[tuple[UUID, UUID], UUID] = {}
        self.logs: list[CorrectionLogEntry] = []

    def add_participant(self, event_id: UUID, user_id: UUID) -> None:
        self.active[(event_id, user_id)] = False
        self.record_ids[(event_id, user_id)] = uuid4()

    async def insert_author_record(
        self, *, event_id: UUID, organizer_id: UUID, now: datetime
    ) -> UUID | None:
        if (event_id, organizer_id) in self.active:
            return None
        self.active[(event_id, organizer_id)] = True
        record_id = self.record_ids[(event_id, organizer_id)] = uuid4()
        return record_id

    async def add_correction_log(self, entry: CorrectionLogEntry) -> None:
        self.logs.append(entry)

    async def list_participant_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return sorted(
            user_id
            for (record_event_id, user_id), is_author in self.active.items()
            if record_event_id == event_id and not is_author
        )


def _not_used(name: str) -> NoReturn:
    raise AssertionError(f"EventMembershipReader.{name} is not used by the attendances jobs")


class FakeEventMembershipReader:
    """`EventMembershipReader` double; only `count_confirmations` answers, from `confirmations`."""

    def __init__(self) -> None:
        self.confirmations: dict[UUID, int] = {}

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        _not_used("is_joined")

    async def get_viewer_relation(self, event_id: UUID, user_id: UUID) -> ViewerRelation:
        _not_used("get_viewer_relation")

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        _not_used("get_user_relations")

    async def list_joined_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        _not_used("list_joined_user_ids")

    async def list_waitlisted_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        _not_used("list_waitlisted_user_ids")

    async def list_participants(self, event_id: UUID) -> Sequence[ParticipantFact]:
        _not_used("list_participants")

    async def count_joined(self, event_id: UUID) -> int:
        _not_used("count_joined")

    async def count_confirmations(self, event_id: UUID) -> int:
        return self.confirmations.get(event_id, 0)

    async def get_counts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventParticipationCounts]:
        _not_used("get_counts")

    async def count_user_active(self, user_id: UUID) -> UserActiveParticipationCounts:
        _not_used("count_user_active")

    async def get_going_counts_at_start(self, event_ids: Sequence[UUID]) -> Mapping[UUID, int]:
        _not_used("get_going_counts_at_start")

    async def get_join_availability(
        self, event_ids: Sequence[UUID], viewer_id: UUID
    ) -> Mapping[UUID, JoinAvailability]:
        _not_used("get_join_availability")
