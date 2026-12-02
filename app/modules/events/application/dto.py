import datetime as dt
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal, TypeVar
from uuid import UUID

from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.catalogs import CatalogItemValue, CatalogReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.media import MediaImageValue, MediaReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.people import PersonReader, PersonRefValue
from app.common.contracts.place_catalog import (
    PlaceAvailabilityStatus,
    PlaceCatalogReader,
    TimeIntervalValue,
)
from app.modules.events.domain.entities import (
    EventCost,
    EventRestriction,
    GeoPoint,
    MeetingPoint,
)
from app.modules.events.domain.enums import (
    ActorKind,
    AuthorAction,
    CancelReasonCode,
    EventLanguage,
    EventState,
    EventType,
    EventWarningCode,
    JoinPolicy,
    PublishVia,
    ReviewReason,
    SkillLevel,
    UpdateOutcome,
)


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
class PlaceHoursDto:
    date: dt.date
    is_closed: bool
    intervals: tuple[TimeIntervalValue, ...]
    access_note: str | None
    availability: PlaceAvailabilityStatus
    checked_at: dt.date | None


@dataclass(frozen=True)
class EventWarningDto:
    code: EventWarningCode
    place_hours: PlaceHoursDto | None


@dataclass(frozen=True)
class EventPlaceCardDto:
    place_id: UUID
    name: str
    kind: str
    kind_label: str
    cover: MediaImageValue | None
    hours: PlaceHoursDto


@dataclass(frozen=True)
class EventLocationDto:
    address: str
    point: GeoPoint
    city: CatalogItemValue
    district: CatalogItemValue | None
    place: EventPlaceCardDto | None


@dataclass(frozen=True)
class EventOrganizerDto:
    person: PersonRefValue
    events_created: int
    events_attended: int
    attendance_rate_percent: int | None
    cancellations_90d: int | None
    force_majeure_cancellations_90d: int | None


@dataclass(frozen=True)
class EventOrganizerCancellationDto:
    cancelled_at: datetime
    reason_code: CancelReasonCode
    reason_text: str | None
    cancelled_by: ActorKind
    counted_in_reputation: bool


@dataclass(frozen=True)
class EventParticipationCountsDto:
    confirmed_count: int
    unconfirmed_count: int
    pending_count: int
    waitlist_count: int


@dataclass(frozen=True)
class EventReviewInfoDto:
    reasons: tuple[ReviewReason, ...]
    requested_at: datetime
    due_at: datetime


@dataclass(frozen=True)
class EventAttributesDto:
    skill_level: SkillLevel | None
    equipment: str | None
    cost: EventCost | None


@dataclass(frozen=True)
class EventOrganizerViewDto:
    """The author's view of one event (events.yaml `EventOrganizerView`)."""

    event_id: UUID
    type: EventType
    state: EventState
    title: str
    description: str
    category: CatalogItemValue
    languages: tuple[EventLanguage, ...]
    start_at: datetime
    end_at: datetime
    location: EventLocationDto
    meeting_point: MeetingPoint | None
    capacity: int
    joined_count: int
    seats_left: int
    is_full: bool
    join_policy: JoinPolicy
    restriction: EventRestriction | None
    attributes: EventAttributesDto
    photos: tuple[MediaImageValue, ...]
    organizer: EventOrganizerDto
    cancellation: EventOrganizerCancellationDto | None
    participation_counts: EventParticipationCountsDto
    available_actions: tuple[AuthorAction, ...]
    review: EventReviewInfoDto | None
    return_reason: str | None
    hidden_reason: str | None
    join_policy_adjusted: bool
    cancellation_counts_in_reputation: bool
    warnings: tuple[EventWarningDto, ...]
    first_published_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class EventPublishResult:
    """`EventPublishResponse`: the event, where it went and the non-blocking warnings."""

    event: EventOrganizerViewDto
    outcome: EventState
    join_policy_adjusted: bool
    warnings: tuple[EventWarningDto, ...]


@dataclass(frozen=True)
class EventUpdateResult:
    """`EventUpdateResponse`."""

    event: EventOrganizerViewDto
    outcome: UpdateOutcome
    participants_notified: bool
    warnings: tuple[EventWarningDto, ...]


@dataclass(frozen=True)
class EventCancelResult:
    """`EventCancelResponse`."""

    event: EventOrganizerViewDto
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


EventTransition = (
    PublishTransition | ReviewTransition | HideTransition | CancelTransition | ReturnTransition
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
