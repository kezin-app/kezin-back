"""In-memory doubles of the attendances tests (attendances-design.md "Interim and test doubles").
They implement the full Protocols; they are test code, never adapters in `app/`."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.event_facts import EventFacts, EventViewerSummary
from app.common.events.envelope import DomainEvent, EventEnvelope
from app.common.events.jobs import JobRequest
from app.modules.attendances.domain.entities import AttendanceEventState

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
    """`EventOutbox` double that keeps the job requests; the lifecycle intake emits no event."""

    def __init__(self) -> None:
        self.requests: list[JobRequest] = []

    async def emit(self, event: DomainEvent) -> EventEnvelope:
        raise AssertionError(f"unexpected event {event.name}")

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
