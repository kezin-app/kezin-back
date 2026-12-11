from dataclasses import dataclass
from datetime import date, datetime
from typing import Final, Literal, TypeVar
from uuid import UUID

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.catalogs import CatalogItemValue, CatalogReader
from app.common.contracts.event_membership import (
    EventMembershipReader,
    JoinAvailability,
    UserEventRelation,
)
from app.common.contracts.media import MediaImageValue, MediaReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.people import PersonReader, PersonRefValue
from app.common.contracts.place_catalog import (
    PlaceAvailabilityStatus,
    PlaceCatalogReader,
    TimeIntervalValue,
)
from app.modules.events.domain.entities import (
    Event,
    EventChange,
    EventCost,
    EventRestriction,
    EventStateTransition,
    GeoPoint,
    MeetingPoint,
)
from app.modules.events.domain.enums import (
    ActorKind,
    AuthorAction,
    CancelReasonCode,
    EventAudience,
    EventLanguage,
    EventState,
    EventType,
    EventWarningCode,
    FeedMode,
    JoinPolicy,
    PublishVia,
    ReviewReason,
    SkillLevel,
    TimeGroup,
    UpdateOutcome,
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


@dataclass(frozen=True)
class EventLocationChoice:
    """Exactly one of a catalog place or a typed address with its map point (BRQ-04 S7.4)."""

    place_id: UUID | None
    address: str | None
    point: GeoPoint | None


@dataclass(frozen=True)
class EventPhotoChoice:
    media_id: UUID
    alt_text: str


@dataclass(frozen=True)
class EventAttributesChoice:
    skill_level: SkillLevel | None
    equipment: str | None
    cost: EventCost | None


@dataclass(frozen=True)
class CreateEventCommand:
    client_draft_id: UUID
    type: EventType
    title: str
    description: str
    category_id: UUID
    languages: tuple[EventLanguage, ...]
    start_at: datetime
    end_at: datetime
    city_id: UUID
    location: EventLocationChoice
    meeting_point: MeetingPoint | None
    capacity: int
    join_policy: JoinPolicy
    restriction: EventRestriction | None
    attributes: EventAttributesChoice | None
    photos: tuple[EventPhotoChoice, ...]


class Unset:
    """Marks a field the request did not send, so `None` can still mean "clear it"."""

    __slots__ = ()


UNSET: Final = Unset()

T = TypeVar("T")


def pick(value: T | Unset, default: T) -> T:
    """The sent value, or `default` when the field was not sent."""
    return default if isinstance(value, Unset) else value


@dataclass(frozen=True)
class UpdateEventCommand:
    """`events_update_event`: only the fields that are not `UNSET` change (BRQ-04 S2)."""

    title: str | Unset = UNSET
    description: str | Unset = UNSET
    category_id: UUID | Unset = UNSET
    languages: tuple[EventLanguage, ...] | Unset = UNSET
    start_at: datetime | Unset = UNSET
    end_at: datetime | Unset = UNSET
    city_id: UUID | Unset = UNSET
    location: EventLocationChoice | Unset = UNSET
    meeting_point: MeetingPoint | None | Unset = UNSET
    capacity: int | Unset = UNSET
    join_policy: JoinPolicy | Unset = UNSET
    restriction: EventRestriction | None | Unset = UNSET
    attributes: EventAttributesChoice | None | Unset = UNSET
    photos: tuple[EventPhotoChoice, ...] | Unset = UNSET


@dataclass(frozen=True)
class ResolvedLocation:
    """An event location after the catalog checks: address, map point, place and district."""

    address: str
    point: GeoPoint
    place_id: UUID | None
    district_id: UUID | None


@dataclass(frozen=True)
class EventWarningDto:
    code: EventWarningCode
    place_hours: PlaceHoursDto | None


@dataclass(frozen=True)
class EventPublishResult:
    """`EventPublishResponse`: the organizer page, where the event went and the warnings."""

    page: EventPageDto
    outcome: EventState
    join_policy_adjusted: bool
    warnings: tuple[EventWarningDto, ...]


@dataclass(frozen=True)
class EventUpdateResult:
    """`EventUpdateResponse`: the organizer page, the outcome and the warnings."""

    page: EventPageDto
    outcome: UpdateOutcome
    participants_notified: bool
    warnings: tuple[EventWarningDto, ...]


@dataclass(frozen=True)
class EventCancelResult:
    """`EventCancelResponse`: the organizer page and whether the cancellation counts."""

    page: EventPageDto
    counted_in_reputation: bool


@dataclass(frozen=True)
class PublishTransition:
    """T1 and T7 of `_lifecycle.md`: the event becomes visible (a first publication or a resume)."""

    via: PublishVia
    post_review_flagged: bool


@dataclass(frozen=True)
class ReviewTransition:
    """T2: the event goes to pre-publication review; `review_round` increases by one."""

    reasons: tuple[ReviewReason, ...]
    always_review: bool


@dataclass(frozen=True)
class HideTransition:
    """T6: a published event becomes `hidden` (`set_joinable(False)`; `events.event.hidden`)."""

    reason_kind: Literal["stop_word_match", "moderator", "removed"]
    reason: str
    case_id: UUID | None = None
    action_id: UUID | None = None
    matched_stop_word_ids: tuple[UUID, ...] = ()
    removed: bool = False


@dataclass(frozen=True)
class CancelTransition:
    """T8: the event is cancelled (`set_joinable(False)`; `events.event.cancelled`)."""

    reason_code: CancelReasonCode
    reason_text: str | None
    counted: bool


@dataclass(frozen=True)
class ReturnTransition:
    """T3, T5 and T5b: the event becomes a returned `draft`. `declined` is a moderator's decline
    of the review (`events.event.review_declined`); `unpublished` is a moderator's unpublish or
    the owner's account status (`events.event.unpublished`, `set_joinable(False)` when it was
    published)."""

    kind: Literal["declined", "unpublished"]
    reason: str
    rule_code: str | None = None
    case_id: UUID | None = None
    action_id: UUID | None = None
    by_account_status: bool = False


@dataclass(frozen=True)
class CompleteTransition:
    """T11: a published event becomes `completed` 24 hours after its end."""


EventTransition = (
    PublishTransition
    | ReviewTransition
    | HideTransition
    | CancelTransition
    | ReturnTransition
    | CompleteTransition
)


@dataclass(frozen=True)
class ModerationActionCommand:
    """The fields of `reports.moderation_action.applied` that act on an event."""

    action_id: UUID
    case_id: UUID | None
    actor_kind: Literal["staff", "system"]
    action_type: str
    event_id: UUID
    expected_target_state: str | None
    review_round: int | None
    rule_code: str | None


@dataclass(frozen=True)
class ModerationRevertCommand:
    """The fields of `reports.moderation_action.reverted` that act on an event."""

    action_id: UUID
    reverted_action_id: UUID
    reverted_action_type: str
    event_id: UUID


@dataclass(frozen=True)
class OwnerStatusCommand:
    """The fields of `users.user.status_changed` v2 events acts on (`_lifecycle.md` T13)."""

    user_id: UUID
    status: str
    previous_status: str
    cause: str
    case_id: UUID | None


@dataclass(frozen=True)
class ParticipationEndedCommand:
    """The fields of `participations.participation.ended` v1 events counts for BRQ-04 A8."""

    event_id: UUID
    end_reason: str
    was_confirmed: bool
    after_organizer_change: bool
    ended_at: datetime


@dataclass(frozen=True)
class MediaEventCommand:
    """The fields of `media.media.rejected` / `hidden` events acts on (`_events.md`)."""

    media_id: UUID
    purpose: str
    reason_code: str


@dataclass(frozen=True)
class PlaceUpdatedCommand:
    """The fields of `places.place.updated` v1 events acts on (`_events.md`)."""

    place_id: UUID
    hours_changed: bool


@dataclass(frozen=True)
class TransitionActor:
    kind: ActorKind
    actor_id: UUID | None
    case_id: UUID | None = None
    reason: str | None = None


@dataclass(frozen=True)
class EventViewReaders:
    """The read ports an event view is assembled from (events.md §5.2)."""

    catalogs: CatalogReader
    places: PlaceCatalogReader
    media: MediaReader
    people: PersonReader
    organizer_stats: OrganizerEventStatsReader
    attendance_stats: AttendanceStatsReader
    membership: EventMembershipReader


@dataclass(frozen=True, slots=True)
class PlaceEventsQueryDto:
    place_id: UUID
    page_number: int
    limit: int


@dataclass(frozen=True, slots=True)
class SavedListQueryDto:
    page_number: int
    limit: int
    sort_key: str
    descending: bool


@dataclass(frozen=True)
class AdminEventListItemDto:
    """One row of `admin_events_list_events`."""

    event: Event
    category: CatalogItemValue
    organizer: PersonRefValue
    going_count: int


@dataclass(frozen=True)
class AdminEventPageDto:
    items: tuple[AdminEventListItemDto, ...]
    page_number: int
    limit: int
    total_items: int


@dataclass(frozen=True)
class AdminEventCountsDto:
    going_count: int
    confirmed_count: int
    waitlist_count: int
    pending_count: int


@dataclass(frozen=True)
class AdminEventCardDto:
    """`admin_events_get_event`: every field of the event for staff (events.admin.yaml)."""

    event: Event
    category: CatalogItemValue
    city: CatalogItemValue
    district: CatalogItemValue | None
    photos: tuple[MediaImageValue, ...]
    organizer: PersonRefValue
    counts: AdminEventCountsDto
    review_case_id: UUID | None
    recording_status: RecordingStatus
    transitions: tuple[EventStateTransition, ...]
    changes: tuple[EventChange, ...]
