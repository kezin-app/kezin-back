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
from app.modules.events.domain.enums import (
    AuthorAction,
    EventAudience,
    EventLanguage,
    FeedMode,
    ReviewReason,
    TimeGroup,
)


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


@dataclass(frozen=True, slots=True)
class FeedQueryDto:
    """What a feed, count or search request carries; defaults are resolved by the use case.

    `near_lat` and `near_lng` are already rounded to 2 decimals and are never stored or logged.
    """

    page_number: int
    limit: int
    sort_key: str | None
    city_id: UUID | None
    district_id: UUID | None
    near_lat: float | None
    near_lng: float | None
    mode: FeedMode | None
    ranking_interest_ids: tuple[UUID, ...]
    category_ids: tuple[UUID, ...]
    date_from: date | None
    date_to: date | None
    languages: tuple[EventLanguage, ...]
    has_free_seats: bool
    query: str | None


@dataclass(frozen=True, slots=True)
class CardViewerStateDto:
    is_saved: bool
    participation_status: Literal["going", "pending"] | None
    waitlist_position: int | None


@dataclass(frozen=True, slots=True)
class EventCardDto:
    """One feed, search or saved card; `viewer` is empty on a guest card."""

    event: Event
    time_group: TimeGroup
    cover: MediaImageValue | None
    category: CatalogItemValue
    city: CatalogItemValue
    district: CatalogItemValue | None
    location_label: str
    joined_count: int
    seats_left: int
    organizer: OrganizerBlockDto
    viewer: CardViewerStateDto | None


@dataclass(frozen=True, slots=True)
class EventCardPageDto:
    items: tuple[EventCardDto, ...]
    page_number: int
    limit: int
    total_items: int
    is_signed_in: bool


@dataclass(frozen=True, slots=True)
class EventIdPageDto:
    """The ids of one page in feed order and how many events the selection holds."""

    ids: tuple[UUID, ...]
    total_items: int


@dataclass(frozen=True, slots=True)
class SavedListQueryDto:
    page_number: int
    limit: int
    sort_key: str
    descending: bool
