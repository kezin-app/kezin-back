from dataclasses import dataclass
from datetime import date, datetime
from typing import TypedDict
from uuid import UUID

from app.modules.events.domain.enums import (
    ActorKind,
    CancelReasonCode,
    EventLanguage,
    EventState,
    EventType,
    JoinPolicy,
    RestrictionGender,
    RestrictionJustification,
    ReviewReason,
    SkillLevel,
)


@dataclass(frozen=True, slots=True)
class GeoPoint:
    """A WGS84 point (events.md §2: `geography(Point,4326)`)."""

    latitude: float
    longitude: float


@dataclass(frozen=True, slots=True)
class EventRestriction:
    age_min: int | None
    age_max: int | None
    gender: RestrictionGender | None
    justification: RestrictionJustification | None


@dataclass(frozen=True, slots=True)
class EventCost:
    amount_kzt: int
    covers: str
    how_paid: str | None


@dataclass(frozen=True, slots=True)
class MeetingPoint:
    address: str
    point: GeoPoint
    note: str | None


@dataclass(frozen=True, slots=True)
class EventCancellation:
    cancelled_at: datetime
    reason_code: CancelReasonCode
    reason_text: str | None
    cancelled_by: ActorKind
    counted: bool | None


@dataclass(frozen=True, slots=True)
class Event:
    """One event as the module stores it (events.md §2 `events`)."""

    id: UUID
    organizer_id: UUID
    client_draft_id: UUID
    type: EventType
    state: EventState
    title: str
    description: str
    category_id: UUID
    languages: tuple[EventLanguage, ...]
    city_id: UUID
    district_id: UUID | None
    start_at: datetime
    end_at: datetime
    location_place_id: UUID | None
    location_address: str
    location_point: GeoPoint
    meeting_point: MeetingPoint | None
    capacity: int
    join_policy: JoinPolicy
    join_policy_adjusted: bool
    restriction: EventRestriction | None
    skill_level: SkillLevel | None
    equipment: str | None
    cost: EventCost | None
    review_reasons: tuple[ReviewReason, ...] | None
    always_review: bool
    review_requested_at: datetime | None
    review_target_due_at: datetime | None
    review_due_at: datetime | None
    post_review_flagged: bool
    return_reason: str | None
    hidden_reason: str | None
    removed_at: datetime | None
    first_published_at: datetime | None
    review_round: int
    unpublished_by_account_status: bool
    published_at: datetime | None
    started_emitted_at: datetime | None
    cancellation: EventCancellation | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


@dataclass(frozen=True, slots=True)
class EventPhoto:
    id: UUID
    event_id: UUID
    media_id: UUID
    alt_text: str
    position: int


@dataclass(frozen=True, slots=True)
class EventChange:
    id: UUID
    event_id: UUID
    changed_fields: tuple[str, ...]
    old_values: dict[str, object]
    changed_at: datetime
    within_two_hours_of_start: bool
    confirmed_count_at_change: int
    left_after_change_count: int
    counted_as_cancellation: bool


@dataclass(frozen=True, slots=True)
class EventStateTransition:
    id: UUID
    event_id: UUID
    from_state: EventState | None
    to_state: EventState
    actor_kind: ActorKind
    actor_id: UUID | None
    case_id: UUID | None
    reason: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class EventSave:
    user_id: UUID
    event_id: UUID
    created_at: datetime


@dataclass(frozen=True, slots=True)
class EventMembershipFacts:
    """The columns of one event the membership interim adapter reads: who organizes it, whether
    it is open to joins by state and start, how many seats it has and how joining works."""

    event_id: UUID
    organizer_id: UUID
    state: EventState
    start_at: datetime
    capacity: int
    join_policy: JoinPolicy


class StateColumns(TypedDict, total=False):
    """The columns a state change may write next to `state` and `updated_at`."""

    published_at: datetime | None
    first_published_at: datetime | None
    post_review_flagged: bool
    return_reason: str | None
    hidden_reason: str | None
    removed_at: datetime | None
    unpublished_by_account_status: bool
    review_reasons: list[str] | None
    always_review: bool
    review_round: int
    review_requested_at: datetime | None
    review_target_due_at: datetime | None
    review_due_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason_code: str | None
    cancel_reason_text: str | None
    cancelled_by: str | None
    cancellation_counted: bool | None
    completed_at: datetime | None
    started_emitted_at: datetime | None


@dataclass(frozen=True, slots=True)
class EventReadRecord:
    """The columns of one event the `EventReader` port exposes, with the point as latitude and
    longitude and the last material change read live from `event_changes`."""

    id: UUID
    organizer_id: UUID
    type: EventType
    state: EventState
    title: str
    category_id: UUID
    city_id: UUID
    start_at: datetime
    end_at: datetime
    capacity: int
    join_policy: JoinPolicy
    restriction: EventRestriction | None
    place_id: UUID | None
    location_address: str
    location_lat: float
    location_lng: float
    meeting_point_address: str | None
    cancelled_at: datetime | None
    cancel_reason_code: CancelReasonCode | None
    cancel_reason_text: str | None
    first_published_at: datetime | None
    last_material_change_at: datetime | None
    review_round: int


@dataclass(frozen=True, slots=True)
class OrganizerStatsRecord:
    """Counts behind `OrganizerEventStats` for one organizer (D-E14-7)."""

    organizer_id: UUID
    events_created: int
    events_held: int
    counted_cancellations: int
    counted_changes: int
    force_majeure_cancellations: int


@dataclass(frozen=True, slots=True)
class ExportedEvent:
    """One event of the requesting user as the data export shows it."""

    id: UUID
    type: EventType
    state: EventState
    title: str
    description: str
    category_id: UUID
    languages: tuple[str, ...]
    city_id: UUID
    start_at: datetime
    end_at: datetime
    location_address: str
    capacity: int
    join_policy: JoinPolicy
    created_at: datetime
    first_published_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason_code: CancelReasonCode | None
    cancel_reason_text: str | None
    completed_at: datetime | None
    photo_alt_texts: tuple[str, ...]
    changes: tuple[EventChange, ...]


@dataclass(frozen=True, slots=True)
class FeedRanking:
    """The ranking inputs of the personalized order: they reorder, they never exclude."""

    interest_ids: tuple[UUID, ...]
    district_id: UUID | None
    near: GeoPoint | None


@dataclass(frozen=True, slots=True)
class FeedCriteria:
    """One selection of Public events for the feed, its count and search (BRQ-03 R1-R6).

    `starts_after` is the earliest start still listed; `excluded_organizer_ids` are the users who
    blocked the viewer; `district_id` is a filter, never a ranking input; `ranking` is `None` for
    the order by start time only. A feed groups by time first; a search orders by title match
    (relevance) or by start time alone.
    """

    city_id: UUID
    now: datetime
    starts_after: datetime
    excluded_organizer_ids: frozenset[UUID]
    category_ids: tuple[UUID, ...]
    languages: tuple[EventLanguage, ...]
    date_from: date | None
    date_to: date | None
    district_id: UUID | None
    query: str | None
    ranking: FeedRanking | None
    group_by_time: bool = True
    title_match_first: bool = False


@dataclass(frozen=True, slots=True)
class SavedEventRef:
    """A saved event the viewer may still be able to see, with what the visibility rule needs."""

    event_id: UUID
    organizer_id: UUID
    type: EventType


@dataclass(frozen=True, slots=True)
class AdminEventSearch:
    """The filters and page of `admin_events_list_events` (events.admin.yaml)."""

    event_id: UUID | None
    title_text: str | None
    organizer_id: UUID | None
    states: tuple[EventState, ...]
    type: EventType | None
    post_review_flagged: bool | None
    start_from: datetime | None
    start_to: datetime | None
    sort_key: str
    descending: bool
    offset: int
    limit: int
