"""Event port. Owner: events. Consumers: participations, attendances, invitations, chats, plans,
notifications, requests, analytics, users (deletion preview).

Until the events epic, users binds it to an interim adapter with no events.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from app.common.contracts.media import MediaImageValue


@dataclass(frozen=True)
class EventRefValue:
    event_id: UUID
    title: str
    type: Literal["public", "private"]
    state: Literal["draft", "under_review", "published", "hidden", "cancelled", "completed"]
    start_at: datetime
    end_at: datetime


@dataclass(frozen=True)
class EventRestrictionFacts:
    age_min: int | None
    age_max: int | None
    gender: Literal["female", "male"] | None
    justification: str


@dataclass(frozen=True)
class EventFacts:
    event_id: UUID
    organizer_id: UUID
    type: Literal["public", "private"]
    state: Literal["draft", "under_review", "published", "hidden", "cancelled", "completed"]
    title: str
    category_id: UUID
    city_id: UUID
    start_at: datetime
    end_at: datetime
    capacity: int
    join_policy: Literal["open", "approval"]
    restriction: EventRestrictionFacts | None
    place_id: UUID | None
    place_name: str | None
    location_text: str  # exact address: callers show it only to members for private events
    location_lat: float
    location_lng: float
    meeting_point_text: str | None
    cover_media_id: UUID | None
    cancelled_at: datetime | None
    first_published_at: datetime | None  # set once; an event with it set is never deleted (AD-16)
    last_material_change_at: datetime | None  # BRQ-05 A8, R9 (read live, never from a payload)
    review_round: int  # increments on every entry into under_review (adversary F8)


@dataclass(frozen=True)
class EventViewerSummary:
    ref: EventRefValue  # event_id, title, type, state, start_at, end_at
    cover: MediaImageValue | None
    place_text: str | None  # address only when the viewer may see it (BRQ-08 R5, BRQ-05 R12)
    cancellation_reason: str | None  # localized


class EventReader(Protocol):
    async def get_event(self, event_id: UUID) -> EventFacts | None: ...

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]: ...

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]: ...

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]: ...

    async def list_recommended_event_ids(
        self,
        city_id: UUID,
        category_ids: Sequence[UUID],
        starting_after: datetime,
        limit: int,
    ) -> Sequence[UUID]: ...
