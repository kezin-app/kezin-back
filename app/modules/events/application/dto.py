from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.event_membership import JoinAvailability, UserEventRelation
from app.common.contracts.media import MediaImageValue
from app.common.contracts.people import PersonRefValue
from app.common.contracts.place_catalog import PlaceAvailabilityStatus, TimeIntervalValue
from app.modules.events.domain.entities import Event, GeoPoint
from app.modules.events.domain.enums import AuthorAction, EventAudience, ReviewReason


@dataclass(frozen=True, slots=True)
class OrganizerBlockDto:
    person: PersonRefValue
    events_created: int
    events_attended: int
    attendance_rate_percent: int | None
    cancellations_90d: int | None
    force_majeure_cancellations_90d: int | None


@dataclass(frozen=True, slots=True)
class PlaceHoursDto:
    on_date: date
    is_closed: bool
    intervals: tuple[TimeIntervalValue, ...]
    access_note: str | None
    availability: PlaceAvailabilityStatus
    checked_at: date | None


@dataclass(frozen=True, slots=True)
class PlaceCardDto:
    place_id: UUID
    name: str
    kind: Literal["nature", "venue"]
    kind_label: str
    cover: MediaImageValue | None
    hours: PlaceHoursDto


@dataclass(frozen=True, slots=True)
class EventLocationDto:
    address: str
    point: GeoPoint
    city: CatalogItemValue
    district: CatalogItemValue | None
    place: PlaceCardDto | None


@dataclass(frozen=True, slots=True)
class ViewerStateDto:
    is_saved: bool
    participation_status: Literal["going", "pending"] | None
    waitlist_position: int | None
    join_availability: JoinAvailability


@dataclass(frozen=True, slots=True)
class ParticipationCountsDto:
    confirmed_count: int
    unconfirmed_count: int
    pending_count: int
    waitlist_count: int


@dataclass(frozen=True, slots=True)
class ReviewInfoDto:
    reasons: tuple[ReviewReason, ...]
    requested_at: datetime
    due_at: datetime


@dataclass(frozen=True, slots=True)
class EventPageDto:
    """One event page; the fields an audience does not receive are left empty."""

    audience: EventAudience
    event: Event
    category: CatalogItemValue
    location: EventLocationDto
    photos: tuple[MediaImageValue, ...]
    organizer: OrganizerBlockDto
    joined_count: int
    seats_left: int
    viewer: ViewerStateDto | None
    participation_counts: ParticipationCountsDto | None
    available_actions: tuple[AuthorAction, ...]
    review: ReviewInfoDto | None
    cancellation_counts_in_reputation: bool


@dataclass(frozen=True, slots=True)
class ResolvedEventDto:
    """An event a viewer may see, the page they get and their relation to it."""

    event: Event
    audience: EventAudience
    relation: UserEventRelation | None
