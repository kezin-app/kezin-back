from __future__ import annotations

from datetime import date as DateValue
from datetime import datetime, time
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.event_membership import JoinAvailability
from app.common.localization.service import translate
from app.common.pagination.schemas import PaginationMeta
from app.common.pagination.utils import build_pagination_meta
from app.common.responses.address import Address, GeoPoint
from app.common.responses.catalog_item import CatalogItem
from app.common.responses.participation_status import ParticipationStatus
from app.common.responses.person_ref import MediaImage, PersonRef
from app.modules.events.application.dto import (
    AdminEventCardDto,
    AdminEventListItemDto,
    AdminEventPageDto,
    CardViewerStateDto,
    CreateEventCommand,
    EventAttributesChoice,
    EventCancelResult,
    EventCardDto,
    EventCardPageDto,
    EventLocationChoice,
    EventLocationDto,
    EventPageDto,
    EventPhotoChoice,
    EventPublishResult,
    EventUpdateResult,
    EventWarningDto,
    OrganizerBlockDto,
    ParticipationCountsDto,
    PlaceCardDto,
    PlaceHoursDto,
    ReviewInfoDto,
    UpdateEventCommand,
    ViewerStateDto,
)
from app.modules.events.domain.entities import (
    Event,
    EventChange,
    EventCost,
    EventStateTransition,
    MeetingPoint,
)
from app.modules.events.domain.entities import EventRestriction as EventRestrictionEntity
from app.modules.events.domain.entities import GeoPoint as EventGeoPoint
from app.modules.events.domain.enums import (
    ActorKind,
    AuthorAction,
    CancelReasonCode,
    EventAudience,
    EventLanguage,
    EventState,
    EventType,
    JoinPolicy,
    RestrictionGender,
    RestrictionJustification,
    ReviewReason,
    SkillLevel,
    UpdateOutcome,
)

# Contract schemas of events.yaml; class names match the component names.

LABEL_MAX_LENGTH = 60
END_OF_DAY = "24:00"
REVIEW_REASON_NAMES: dict[ReviewReason, str] = {
    ReviewReason.PILOT: "pilot_pre_review",
    ReviewReason.TWO_PERSON: "two_person_public_event",
    ReviewReason.GENDER_RESTRICTED: "gender_restriction",
    ReviewReason.STOP_WORD_AMBIGUOUS: "ambiguous_stop_word_match",
    ReviewReason.STOP_WORD_AUTO_HIDDEN: "post_publication_review",
}
ReviewReasonValue = Literal[
    "pilot_pre_review",
    "post_publication_review",
    "two_person_public_event",
    "gender_restriction",
    "ambiguous_stop_word_match",
]
WarningCodeValue = Literal[
    "place_closed_at_event_time", "place_closed_for_season", "start_within_60_minutes"
]


MAX_PHOTOS = 5
SpokenLanguageValue = Literal["ru", "kk", "en", "other"]


class EventGender(StrEnum):
    FEMALE = "female"
    MALE = "male"


class EventSkillLevel(StrEnum):
    ANY = "any"
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


PlaceKindValue = Literal["nature", "venue"]
PlaceAvailabilityValue = Literal["open", "closed", "closed_for_season", "unknown"]
HoursTime = Annotated[str, Field(pattern=r"^([01]\d|2[0-4]):[0-5]\d$")]


def _to_point(point: EventGeoPoint) -> GeoPoint:
    return GeoPoint(lat=point.latitude, lng=point.longitude)


def _clock_text(value: time, *, closing: bool) -> str:
    if closing and value == time(0, 0):
        return END_OF_DAY
    return value.strftime("%H:%M")


class EventUpdateOutcome(StrEnum):
    SAVED = "saved"
    HIDDEN_PENDING_REVIEW = "hidden_pending_review"


class EventUpdateRequest(BaseModel):
    """A partial edit: only the sent fields change; `type` cannot change. `photos` replaces the
    whole list, and null clears `meeting_point`, `restriction` or `attributes` (BRQ-04 S2, A9)."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"minProperties": 1})

    title: str | SkipJsonSchema[None] = Field(
        None, json_schema_extra={"minLength": 5, "maxLength": 80}
    )
    description: str | SkipJsonSchema[None] = Field(
        None, json_schema_extra={"minLength": 20, "maxLength": 2000}
    )
    category_id: UUID | SkipJsonSchema[None] = None
    languages: Annotated[list[SpokenLanguageValue], Field(min_length=1)] | SkipJsonSchema[None] = (
        Field(None, json_schema_extra={"uniqueItems": True})
    )
    start_at: AwareDatetime | SkipJsonSchema[None] = None
    end_at: AwareDatetime | SkipJsonSchema[None] = None
    city_id: UUID | SkipJsonSchema[None] = None
    location: EventLocationInput | SkipJsonSchema[None] = None
    meeting_point: EventMeetingPointInput | None = None
    capacity: int | SkipJsonSchema[None] = Field(None, ge=2)
    join_policy: JoinPolicy | SkipJsonSchema[None] = None
    restriction: EventRestrictionInput | None = None
    attributes: EventAttributesInput | None = None
    photos: list[EventPhotoInput] | SkipJsonSchema[None] = Field(
        None, json_schema_extra={"maxItems": 5}
    )

    @model_validator(mode="after")
    def _only_nullable_fields_are_null(self) -> EventUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("at_least_one_field_required")
        nullable = {"meeting_point", "restriction", "attributes"}
        for name in self.model_fields_set - nullable:
            if getattr(self, name) is None:
                raise ValueError(f"{name} must not be null")
        if self.languages is not None and len(set(self.languages)) != len(self.languages):
            raise ValueError("duplicate values")
        if self.photos is not None and len(self.photos) > MAX_PHOTOS:
            raise ValueError("too many photos")
        return self

    def to_command(self) -> UpdateEventCommand:
        sent = self.model_fields_set
        values: dict[str, Any] = {}
        if "title" in sent:
            values["title"] = self.title
        if "description" in sent:
            values["description"] = self.description
        if "category_id" in sent:
            values["category_id"] = self.category_id
        if "languages" in sent and self.languages is not None:
            values["languages"] = tuple(EventLanguage(language) for language in self.languages)
        if "start_at" in sent:
            values["start_at"] = self.start_at
        if "end_at" in sent:
            values["end_at"] = self.end_at
        if "city_id" in sent:
            values["city_id"] = self.city_id
        if "location" in sent and self.location is not None:
            values["location"] = self.location.to_choice()
        if "meeting_point" in sent:
            values["meeting_point"] = (
                None if self.meeting_point is None else self.meeting_point.to_entity()
            )
        if "capacity" in sent:
            values["capacity"] = self.capacity
        if "join_policy" in sent:
            values["join_policy"] = self.join_policy
        if "restriction" in sent:
            values["restriction"] = (
                None if self.restriction is None else self.restriction.to_entity()
            )
        if "attributes" in sent:
            values["attributes"] = None if self.attributes is None else self.attributes.to_choice()
        if "photos" in sent and self.photos is not None:
            values["photos"] = tuple(photo.to_choice() for photo in self.photos)
        return UpdateEventCommand(**values)


class EventCancelReasonCode(StrEnum):
    WEATHER_OR_FORCE_MAJEURE = "weather_or_force_majeure"
    NOT_ENOUGH_PARTICIPANTS = "not_enough_participants"
    ORGANIZER_CANNOT_ATTEND = "organizer_cannot_attend"
    VENUE_UNAVAILABLE = "venue_unavailable"
    OTHER = "other"


class EventCancelRequest(BaseModel):
    """The reason an organizer gives; `other` needs text (BRQ-04 S3.1, R9, AC7)."""

    model_config = ConfigDict(extra="forbid")

    reason_code: EventCancelReasonCode
    reason_text: str | None = Field(..., min_length=1, max_length=500)


class EventTimeInterval(BaseModel):
    """Opening interval of the place; local time Asia/Almaty, 24:00 = end of day."""

    model_config = ConfigDict(extra="forbid")

    opens: HoursTime
    closes: HoursTime


class EventPlaceHours(BaseModel):
    """Hours of the place on the event date, not today (BRQ-04 S7.6, AC18, R14, A20)."""

    model_config = ConfigDict(extra="forbid")

    date: DateValue
    is_closed: bool
    intervals: list[EventTimeInterval]
    access_note: str | None = Field(..., min_length=1, max_length=300)
    availability: PlaceAvailabilityValue
    checked_at: DateValue | None

    @classmethod
    def from_dto(cls, dto: PlaceHoursDto) -> EventPlaceHours:
        return cls(
            date=dto.on_date,
            is_closed=dto.is_closed,
            intervals=[
                EventTimeInterval(
                    opens=_clock_text(interval.opens, closing=False),
                    closes=_clock_text(interval.closes, closing=True),
                )
                for interval in dto.intervals
            ],
            access_note=dto.access_note,
            availability=dto.availability.value,
            checked_at=dto.checked_at,
        )


class EventPlaceCard(BaseModel):
    """Place card on the event page (BRQ-04 S7.6, AC16, AC18)."""

    model_config = ConfigDict(extra="forbid")

    place_id: UUID
    name: str = Field(..., min_length=1, max_length=120)
    kind: PlaceKindValue
    kind_label: str = Field(..., min_length=1, max_length=80)
    cover: MediaImage | None
    hours: EventPlaceHours

    @classmethod
    def from_dto(cls, dto: PlaceCardDto) -> EventPlaceCard:
        return cls(
            place_id=dto.place_id,
            name=dto.name,
            kind=dto.kind,
            kind_label=dto.kind_label,
            cover=MediaImage.from_value(dto.cover) if dto.cover is not None else None,
            hours=EventPlaceHours.from_dto(dto.hours),
        )


class EventLocation(BaseModel):
    """Event Location; `district` is derived server-side (Decision Q-DISTRICT)."""

    model_config = ConfigDict(extra="forbid")

    address: Address
    city: CatalogItem
    district: CatalogItem | None
    place: EventPlaceCard | None

    @classmethod
    def from_dto(cls, dto: EventLocationDto) -> EventLocation:
        return cls(
            address=Address(text=dto.address, point=_to_point(dto.point)),
            city=CatalogItem.from_value(dto.city),
            district=_optional_item(dto.district),
            place=EventPlaceCard.from_dto(dto.place) if dto.place is not None else None,
        )


class EventMeetingPoint(BaseModel):
    """Optional Meeting Point, separate from the Event Location (BRQ-04 R6, 4.7)."""

    model_config = ConfigDict(extra="forbid")

    address: Address
    note: str | None = Field(..., min_length=1, max_length=200)

    @classmethod
    def from_entity(cls, meeting_point: MeetingPoint) -> EventMeetingPoint:
        return cls(
            address=Address(text=meeting_point.address, point=_to_point(meeting_point.point)),
            note=meeting_point.note,
        )


def restriction_label(restriction: EventRestrictionEntity) -> str:
    """The localized card label: gender, then the age range («Только для женщин, 18–35»)."""
    parts: list[str] = []
    if restriction.gender is RestrictionGender.FEMALE:
        parts.append(translate("event_restriction_label_female"))
    elif restriction.gender is RestrictionGender.MALE:
        parts.append(translate("event_restriction_label_male"))
    if restriction.age_min is not None and restriction.age_max is not None:
        parts.append(f"{restriction.age_min}–{restriction.age_max}")
    elif restriction.age_min is not None:
        parts.append(
            translate("event_restriction_label_age_from").format(age_min=restriction.age_min)
        )
    elif restriction.age_max is not None:
        parts.append(
            translate("event_restriction_label_age_to").format(age_max=restriction.age_max)
        )
    return ", ".join(parts)[:LABEL_MAX_LENGTH]


class EventRestriction(BaseModel):
    """Declared restriction, shown as a label; it never filters the feed (BRQ-04 R5)."""

    model_config = ConfigDict(extra="forbid")

    age_min: int | None = Field(..., ge=18, le=120)
    age_max: int | None = Field(..., ge=18, le=120)
    gender: EventGender | None
    justification: RestrictionJustification
    label: str = Field(..., min_length=1, max_length=LABEL_MAX_LENGTH)
    justification_text: str = Field(..., min_length=1, max_length=120)

    @classmethod
    def from_entity(cls, restriction: EventRestrictionEntity) -> EventRestriction | None:
        if restriction.justification is None:
            return None
        return cls(
            age_min=restriction.age_min,
            age_max=restriction.age_max,
            gender=EventGender(restriction.gender) if restriction.gender else None,
            justification=restriction.justification,
            label=restriction_label(restriction),
            justification_text=translate(
                f"event_restriction_justification_{restriction.justification.value}"
            ),
        )


class EventCostOutside(BaseModel):
    """Cost outside Kezin: amount and what it covers (BRQ-04 A4)."""

    model_config = ConfigDict(extra="forbid")

    amount_kzt: int = Field(..., ge=0)
    covers: str = Field(..., min_length=1, max_length=200)
    how_paid: str | None = Field(..., min_length=1, max_length=200)

    @classmethod
    def from_entity(cls, cost: EventCost) -> EventCostOutside:
        return cls(amount_kzt=cost.amount_kzt, covers=cost.covers, how_paid=cost.how_paid)


class EventAttributes(BaseModel):
    """Informational attributes; never join restrictions (BRQ-04 S1.2, R5)."""

    model_config = ConfigDict(extra="forbid")

    skill_level: EventSkillLevel | None
    equipment: str | None = Field(..., min_length=1, max_length=300)
    cost_outside: EventCostOutside | None

    @classmethod
    def from_entity(cls, event: Event) -> EventAttributes:
        return cls(
            skill_level=EventSkillLevel(event.skill_level) if event.skill_level else None,
            equipment=event.equipment,
            cost_outside=EventCostOutside.from_entity(event.cost) if event.cost else None,
        )


class EventOrganizer(BaseModel):
    """Organizer block of cards and pages; wording never says «verified» (BRQ-02 R3, R15)."""

    model_config = ConfigDict(extra="forbid")

    person: PersonRef
    is_commercial: bool
    events_created: int = Field(..., ge=0)
    events_attended: int = Field(..., ge=0)
    attendance_rate_percent: int | None = Field(..., ge=0, le=100)
    cancellations_90d: int | None = Field(..., ge=0)
    force_majeure_cancellations_90d: int | None = Field(..., ge=0)

    @classmethod
    def from_dto(cls, dto: OrganizerBlockDto) -> EventOrganizer:
        return cls(
            person=PersonRef.from_value(dto.person),
            is_commercial=dto.person.is_commercial,
            events_created=dto.events_created,
            events_attended=dto.events_attended,
            attendance_rate_percent=dto.attendance_rate_percent,
            cancellations_90d=dto.cancellations_90d,
            force_majeure_cancellations_90d=dto.force_majeure_cancellations_90d,
        )


def _reason_label(code: CancelReasonCode) -> str:
    return translate(f"event_cancel_reason_{code.value}")


class EventCancellation(BaseModel):
    """Shown on a cancelled event page: the reason category (BRQ-12 A2, BRQ-04 S3). A going
    participant also reads the text the Organizer typed for "other" (BRQ-04 S3.1); every other
    audience gets null."""

    model_config = ConfigDict(extra="forbid")

    cancelled_at: datetime
    reason_code: CancelReasonCode
    reason_label: str = Field(..., min_length=1, max_length=120)
    reason_text: str | None = Field(..., min_length=1, max_length=500)


class EventOrganizerCancellation(BaseModel):
    """Cancellation as the author sees it (BRQ-04 S3, R9, A10, A11)."""

    model_config = ConfigDict(extra="forbid")

    cancelled_at: datetime
    reason_code: CancelReasonCode
    reason_label: str = Field(..., min_length=1, max_length=120)
    reason_text: str | None = Field(..., min_length=1, max_length=500)
    cancelled_by: ActorKind
    counted_in_reputation: bool


class EventParticipationCounts(BaseModel):
    """Counts for the author (BRQ-05 4.2, S4.2)."""

    model_config = ConfigDict(extra="forbid")

    confirmed_count: int = Field(..., ge=0)
    unconfirmed_count: int = Field(..., ge=0)
    pending_count: int = Field(..., ge=0)
    waitlist_count: int = Field(..., ge=0)

    @classmethod
    def from_dto(cls, dto: ParticipationCountsDto) -> EventParticipationCounts:
        return cls(
            confirmed_count=dto.confirmed_count,
            unconfirmed_count=dto.unconfirmed_count,
            pending_count=dto.pending_count,
            waitlist_count=dto.waitlist_count,
        )


class EventReviewInfo(BaseModel):
    """Review status for the author (BRQ-04 S4.1, R10)."""

    model_config = ConfigDict(extra="forbid")

    reasons: list[ReviewReasonValue] = Field(..., min_length=1)
    requested_at: datetime
    due_at: datetime

    @classmethod
    def from_dto(cls, dto: ReviewInfoDto) -> EventReviewInfo:
        return cls(
            reasons=[REVIEW_REASON_NAMES[reason] for reason in dto.reasons],  # type: ignore[misc]
            requested_at=dto.requested_at,
            due_at=dto.due_at,
        )


class EventWarning(BaseModel):
    """Non-blocking warning returned on publish or save (BRQ-04 A19, A3, AC17)."""

    model_config = ConfigDict(extra="forbid")

    code: WarningCodeValue
    message: str = Field(..., min_length=1, max_length=300)
    place_hours: EventPlaceHours | None


class EventViewerState(BaseModel):
    """The signed-in viewer's own state: participation and saves (BRQ-03 S1.4, A1, A2)."""

    model_config = ConfigDict(extra="forbid")

    is_saved: bool
    participation_status: ParticipationStatus | None
    waitlist_position: int | None = Field(..., ge=1)
    join_availability: JoinAvailability

    @classmethod
    def from_dto(cls, dto: ViewerStateDto) -> EventViewerState:
        return cls(
            is_saved=dto.is_saved,
            participation_status=(
                ParticipationStatus(dto.participation_status) if dto.participation_status else None
            ),
            waitlist_position=dto.waitlist_position,
            join_availability=dto.join_availability,
        )


def _optional_item(item: CatalogItemValue | None) -> CatalogItem | None:
    return CatalogItem.from_value(item) if item is not None else None


class _EventPageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    type: EventType
    state: EventState
    title: str = Field(..., min_length=5, max_length=80)
    description: str = Field(..., min_length=20, max_length=2000)
    category: CatalogItem
    languages: list[EventLanguage] = Field(
        ..., min_length=1, json_schema_extra={"uniqueItems": True}
    )
    start_at: datetime
    end_at: datetime
    location: EventLocation
    meeting_point: EventMeetingPoint | None
    capacity: int = Field(..., ge=2)
    joined_count: int = Field(..., ge=0)
    seats_left: int = Field(..., ge=0)
    is_full: bool
    join_policy: JoinPolicy
    restriction: EventRestriction | None
    attributes: EventAttributes
    photos: list[MediaImage] = Field(..., max_length=5)
    organizer: EventOrganizer


def _body_values(dto: EventPageDto) -> dict[str, object]:
    event = dto.event
    return {
        "event_id": event.id,
        "type": event.type,
        "state": event.state,
        "title": event.title,
        "description": event.description,
        "category": CatalogItem.from_value(dto.category),
        "languages": list(event.languages),
        "start_at": event.start_at,
        "end_at": event.end_at,
        "location": EventLocation.from_dto(dto.location),
        "meeting_point": (
            EventMeetingPoint.from_entity(event.meeting_point) if event.meeting_point else None
        ),
        "capacity": event.capacity,
        "joined_count": dto.joined_count,
        "seats_left": dto.seats_left,
        "is_full": dto.seats_left == 0,
        "join_policy": event.join_policy,
        "restriction": (
            EventRestriction.from_entity(event.restriction) if event.restriction else None
        ),
        "attributes": EventAttributes.from_entity(event),
        "photos": [MediaImage.from_value(photo) for photo in dto.photos],
        "organizer": EventOrganizer.from_dto(dto.organizer),
    }


def _public_cancellation(
    dto: EventPageDto, *, participant: bool = False
) -> EventCancellation | None:
    cancellation = dto.event.cancellation
    if cancellation is None:
        return None
    return EventCancellation(
        cancelled_at=cancellation.cancelled_at,
        reason_code=cancellation.reason_code,
        reason_label=_reason_label(cancellation.reason_code),
        reason_text=(
            cancellation.reason_text
            if participant and cancellation.reason_code is CancelReasonCode.OTHER
            else None
        ),
    )


def _viewer(dto: EventPageDto) -> EventViewerState:
    if dto.viewer is None:
        raise ValueError("a signed-in page has the viewer's state")
    return EventViewerState.from_dto(dto.viewer)


class EventGuestView(_EventPageBody):
    """Public Event page for a guest: no viewer state, no participant data (BRQ-12 S1, R1, R3)."""

    audience: Literal["guest"]
    cancellation: EventCancellation | None

    @classmethod
    def from_dto(cls, dto: EventPageDto) -> EventGuestView:
        return cls(**_body_values(dto), audience="guest", cancellation=_public_cancellation(dto))  # type: ignore[arg-type]


class EventPublicView(_EventPageBody):
    """Public Event page for a signed-in user who is not a member (BRQ-05 S6.1, R11)."""

    audience: Literal["public"]
    cancellation: EventCancellation | None
    viewer: EventViewerState

    @classmethod
    def from_dto(cls, dto: EventPageDto) -> EventPublicView:
        return cls(
            audience="public",
            **_body_values(dto),  # type: ignore[arg-type]
            cancellation=_public_cancellation(dto),
            viewer=_viewer(dto),
        )


class EventMemberView(_EventPageBody):
    """Event page of a going participant; for a Private Event the only view with the details
    (BRQ-05 S6.2, R11, R12; BRQ-12 A10, R3)."""

    audience: Literal["member"]
    cancellation: EventCancellation | None
    viewer: EventViewerState

    @classmethod
    def from_dto(cls, dto: EventPageDto) -> EventMemberView:
        return cls(
            audience="member",
            **_body_values(dto),  # type: ignore[arg-type]
            cancellation=_public_cancellation(dto, participant=True),
            viewer=_viewer(dto),
        )


class EventRestrictedView(BaseModel):
    """Private Event page of a non-member with a request, a waitlist entry or a join right: only
    title, dates, organizer and the Private type (Decision Q-EVENTS-3; BRQ-12 R3, A10)."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    audience: Literal["restricted"]
    type: EventType
    state: EventState
    title: str = Field(..., min_length=5, max_length=80)
    start_at: datetime
    end_at: datetime
    organizer: EventOrganizer
    viewer: EventViewerState

    @classmethod
    def from_dto(cls, dto: EventPageDto) -> EventRestrictedView:
        event = dto.event
        return cls(
            audience="restricted",
            event_id=event.id,
            type=event.type,
            state=event.state,
            title=event.title,
            start_at=event.start_at,
            end_at=event.end_at,
            organizer=EventOrganizer.from_dto(dto.organizer),
            viewer=_viewer(dto),
        )


class EventOrganizerView(_EventPageBody):
    """The author's view: everything plus counts, «Действия», review and moderation state
    (BRQ-04 S2, S4, S6, S8, R12, R15, A5, A6, A10, A22; BRQ-05 4.2)."""

    audience: Literal["organizer"]
    cancellation: EventOrganizerCancellation | None
    participation_counts: EventParticipationCounts
    available_actions: list[AuthorAction]
    review: EventReviewInfo | None
    return_reason: str | None = Field(..., min_length=1, max_length=1000)
    hidden_reason: str | None = Field(..., min_length=1, max_length=1000)
    join_policy_adjusted: bool
    cancellation_counts_in_reputation: bool
    warnings: list[EventWarning]
    first_published_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_dto(cls, dto: EventPageDto) -> EventOrganizerView:
        event = dto.event
        cancellation = event.cancellation
        counts = dto.participation_counts
        if counts is None:
            raise ValueError("the organizer page has the participation counts")
        return cls(
            audience="organizer",
            **_body_values(dto),  # type: ignore[arg-type]
            cancellation=(
                EventOrganizerCancellation(
                    cancelled_at=cancellation.cancelled_at,
                    reason_code=cancellation.reason_code,
                    reason_label=_reason_label(cancellation.reason_code),
                    reason_text=cancellation.reason_text,
                    cancelled_by=cancellation.cancelled_by,
                    counted_in_reputation=bool(cancellation.counted),
                )
                if cancellation
                else None
            ),
            participation_counts=EventParticipationCounts.from_dto(counts),
            available_actions=list(dto.available_actions),
            review=EventReviewInfo.from_dto(dto.review) if dto.review else None,
            return_reason=event.return_reason,
            hidden_reason=event.hidden_reason,
            join_policy_adjusted=event.join_policy_adjusted,
            cancellation_counts_in_reputation=dto.cancellation_counts_in_reputation,
            warnings=[],
            first_published_at=event.first_published_at,
            created_at=event.created_at,
            updated_at=event.updated_at,
        )


EventDetailResponse = Annotated[
    EventGuestView | EventPublicView | EventMemberView | EventRestrictedView | EventOrganizerView,
    Field(discriminator="audience"),
]


def build_event_detail(dto: EventPageDto) -> EventDetailResponse:
    """The view of the audience the page was resolved for."""
    match dto.audience:
        case EventAudience.ORGANIZER:
            return EventOrganizerView.from_dto(dto)
        case EventAudience.MEMBER:
            return EventMemberView.from_dto(dto)
        case EventAudience.PUBLIC:
            return EventPublicView.from_dto(dto)
        case EventAudience.RESTRICTED:
            return EventRestrictedView.from_dto(dto)
        case EventAudience.GUEST:
            return EventGuestView.from_dto(dto)


class SpokenLanguage(StrEnum):
    RU = "ru"
    KK = "kk"
    EN = "en"
    OTHER = "other"


class EventTimeGroup(StrEnum):
    TODAY = "today"
    TOMORROW = "tomorrow"
    THIS_WEEKEND = "this_weekend"
    LATER = "later"


class EventFeedMode(StrEnum):
    PERSONALIZED = "personalized"
    NON_PERSONALIZED = "non_personalized"


class EventCardViewer(BaseModel):
    """Card status of the signed-in viewer: joined, requested or waitlisted (BRQ-03 S1.4)."""

    model_config = ConfigDict(extra="forbid")

    is_saved: bool
    participation_status: ParticipationStatus | None
    waitlist_position: int | None = Field(..., ge=1)

    @classmethod
    def from_dto(cls, dto: CardViewerStateDto) -> EventCardViewer:
        return cls(
            is_saved=dto.is_saved,
            participation_status=(
                ParticipationStatus(dto.participation_status) if dto.participation_status else None
            ),
            waitlist_position=dto.waitlist_position,
        )


class EventCard(BaseModel):
    """Feed and search card for guests; no participant data (BRQ-03 4.7, BRQ-12 S2.2, R1)."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    type: EventType
    state: EventState
    title: str = Field(..., min_length=5, max_length=80)
    start_at: datetime
    end_at: datetime
    time_group: EventTimeGroup
    cover: MediaImage | None
    category: CatalogItem
    city: CatalogItem
    district: CatalogItem | None
    location_label: str = Field(..., min_length=1, max_length=120)
    capacity: int = Field(..., ge=2)
    joined_count: int = Field(..., ge=0)
    seats_left: int = Field(..., ge=0)
    is_full: bool
    restriction_label: str | None = Field(..., min_length=1, max_length=LABEL_MAX_LENGTH)
    organizer: EventOrganizer

    @classmethod
    def from_dto(cls, dto: EventCardDto) -> EventCard:
        return cls(**_card_values(dto))


class EventViewerCard(EventCard):
    """The card of a signed-in user: the guest card plus the viewer's own state."""

    viewer: EventCardViewer

    @classmethod
    def from_dto(cls, dto: EventCardDto) -> EventViewerCard:
        if dto.viewer is None:
            raise ValueError("a signed-in card has the viewer's state")
        return cls(**_card_values(dto), viewer=EventCardViewer.from_dto(dto.viewer))


def _card_values(dto: EventCardDto) -> dict[str, Any]:
    event = dto.event
    return {
        "event_id": event.id,
        "type": event.type,
        "state": event.state,
        "title": event.title,
        "start_at": event.start_at,
        "end_at": event.end_at,
        "time_group": EventTimeGroup(dto.time_group.value),
        "cover": MediaImage.from_value(dto.cover) if dto.cover else None,
        "category": CatalogItem.from_value(dto.category),
        "city": CatalogItem.from_value(dto.city),
        "district": _optional_item(dto.district),
        "location_label": dto.location_label,
        "capacity": event.capacity,
        "joined_count": dto.joined_count,
        "seats_left": dto.seats_left,
        "is_full": dto.seats_left == 0,
        "restriction_label": (
            restriction_label(event.restriction) if event.restriction is not None else None
        ),
        "organizer": EventOrganizer.from_dto(dto.organizer),
    }


class EventCardPageResponse(BaseModel):
    """Guest page of cards."""

    model_config = ConfigDict(extra="forbid")

    items: list[EventCard]
    pagination: PaginationMeta


class EventViewerCardPageResponse(BaseModel):
    """Signed-in page of cards."""

    model_config = ConfigDict(extra="forbid")

    items: list[EventViewerCard]
    pagination: PaginationMeta


EventFeedResponse = EventCardPageResponse | EventViewerCardPageResponse


def build_viewer_card_page(dto: EventCardPageDto) -> EventViewerCardPageResponse:
    """A page of signed-in cards, as the saved list returns."""
    return EventViewerCardPageResponse(
        items=[EventViewerCard.from_dto(card) for card in dto.items],
        pagination=build_pagination_meta(
            page=dto.page_number, limit=dto.limit, total_items=dto.total_items
        ),
    )


def build_event_feed(dto: EventCardPageDto) -> EventFeedResponse:
    """Guests get `EventCardPageResponse`, signed-in users `EventViewerCardPageResponse`."""
    pagination = build_pagination_meta(
        page=dto.page_number, limit=dto.limit, total_items=dto.total_items
    )
    if dto.is_signed_in:
        return EventViewerCardPageResponse(
            items=[EventViewerCard.from_dto(card) for card in dto.items], pagination=pagination
        )
    return EventCardPageResponse(
        items=[EventCard.from_dto(card) for card in dto.items], pagination=pagination
    )


class EventFeedCountResponse(BaseModel):
    """Live count for the «Показать N встреч» button (BRQ-03 S3.2)."""

    model_config = ConfigDict(extra="forbid")

    count: int = Field(..., ge=0)


# Write operations: the requests of `events_create_event` and the shared inputs.


class EventLocationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    place_id: UUID | None = Field(...)
    address: Address | None = Field(...)

    def to_choice(self) -> EventLocationChoice:
        return EventLocationChoice(
            place_id=self.place_id,
            address=None if self.address is None else self.address.text,
            point=None
            if self.address is None
            else EventGeoPoint(latitude=self.address.point.lat, longitude=self.address.point.lng),
        )


class EventMeetingPointInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: Address
    note: str | None = Field(..., min_length=1, max_length=200)

    def to_entity(self) -> MeetingPoint:
        return MeetingPoint(
            address=self.address.text,
            point=EventGeoPoint(latitude=self.address.point.lat, longitude=self.address.point.lng),
            note=self.note,
        )


class EventRestrictionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    age_min: int | None = Field(..., ge=18, le=120)
    age_max: int | None = Field(..., ge=18, le=120)
    gender: EventGender | None = Field(...)
    justification: RestrictionJustification

    def to_entity(self) -> EventRestrictionEntity:
        return EventRestrictionEntity(
            age_min=self.age_min,
            age_max=self.age_max,
            gender=None if self.gender is None else RestrictionGender(self.gender.value),
            justification=self.justification,
        )


class EventPhotoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: UUID
    alt_text: str = Field(..., max_length=120)

    def to_choice(self) -> EventPhotoChoice:
        return EventPhotoChoice(media_id=self.media_id, alt_text=self.alt_text)


class EventAttributesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_level: EventSkillLevel | None = None
    equipment: str | None = Field(default=None, min_length=1, max_length=300)
    cost_outside: EventCostOutside | None = None

    def to_choice(self) -> EventAttributesChoice:
        return EventAttributesChoice(
            skill_level=None if self.skill_level is None else SkillLevel(self.skill_level.value),
            equipment=self.equipment,
            cost=None
            if self.cost_outside is None
            else EventCost(
                amount_kzt=self.cost_outside.amount_kzt,
                covers=self.cost_outside.covers,
                how_paid=self.cost_outside.how_paid,
            ),
        )


class EventCreateRequest(BaseModel):
    """The device Draft submitted on Publish (BRQ-04 S1.2, 4.7)."""

    model_config = ConfigDict(extra="forbid")

    client_draft_id: UUID = Field(
        ..., description="A repeated create with the same id returns the existing event."
    )
    type: EventType
    title: str = Field(..., min_length=5, max_length=80)
    description: str = Field(..., min_length=20, max_length=2000)
    category_id: UUID
    languages: Annotated[
        list[SpokenLanguageValue],
        Field(min_length=1, json_schema_extra={"uniqueItems": True}),
    ]
    start_at: AwareDatetime
    end_at: AwareDatetime
    city_id: UUID
    location: EventLocationInput
    meeting_point: EventMeetingPointInput | None = None
    capacity: int = Field(
        ...,
        ge=2,
        description="Total people including the Organizer; participant seats = capacity - 1.",
    )
    join_policy: JoinPolicy
    restriction: EventRestrictionInput | None = None
    attributes: EventAttributesInput | None = None
    photos: list[EventPhotoInput] = Field(default_factory=list, max_length=5)

    @field_validator("languages")
    @classmethod
    def _languages_are_unique(cls, value: list[SpokenLanguageValue]) -> list[SpokenLanguageValue]:
        if len(set(value)) != len(value):
            raise ValueError("duplicate values")
        return value

    def to_command(self) -> CreateEventCommand:
        return CreateEventCommand(
            client_draft_id=self.client_draft_id,
            type=self.type,
            title=self.title,
            description=self.description,
            category_id=self.category_id,
            languages=tuple(EventLanguage(language) for language in self.languages),
            start_at=self.start_at,
            end_at=self.end_at,
            city_id=self.city_id,
            location=self.location.to_choice(),
            meeting_point=None if self.meeting_point is None else self.meeting_point.to_entity(),
            capacity=self.capacity,
            join_policy=self.join_policy,
            restriction=None if self.restriction is None else self.restriction.to_entity(),
            attributes=None if self.attributes is None else self.attributes.to_choice(),
            photos=tuple(photo.to_choice() for photo in self.photos),
        )


def _warning(dto: EventWarningDto) -> EventWarning:
    return EventWarning(
        code=dto.code.value,
        message=translate(f"event_warning_{dto.code.value}"),
        place_hours=None if dto.place_hours is None else EventPlaceHours.from_dto(dto.place_hours),
    )


class EventPublishResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: EventOrganizerView
    outcome: Literal["published", "under_review"]
    join_policy_adjusted: bool = Field(..., description="Open was switched to Approval (A5).")
    warnings: list[EventWarning]

    @classmethod
    def from_dto(cls, dto: EventPublishResult) -> EventPublishResponse:
        warnings = [_warning(warning) for warning in dto.warnings]
        return cls(
            event=EventOrganizerView.from_dto(dto.page).model_copy(update={"warnings": warnings}),
            outcome="published" if dto.outcome is EventState.PUBLISHED else "under_review",
            join_policy_adjusted=dto.join_policy_adjusted,
            warnings=warnings,
        )


class EventSaveResponse(BaseModel):
    """Whether the event is saved after the call (Decision Q-SAVE)."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    is_saved: bool


class EventUpdateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: EventOrganizerView
    outcome: EventUpdateOutcome
    participants_notified: bool = Field(
        ...,
        description=(
            "Date, time, Event Location or Meeting Point changed: joined and waitlisted users "
            "are notified and confirmations reset (BRQ-04 S2.2, R8)."
        ),
    )
    warnings: list[EventWarning]

    @classmethod
    def from_dto(cls, dto: EventUpdateResult) -> EventUpdateResponse:
        warnings = [_warning(warning) for warning in dto.warnings]
        return cls(
            event=EventOrganizerView.from_dto(dto.page).model_copy(update={"warnings": warnings}),
            outcome=EventUpdateOutcome(UpdateOutcome(dto.outcome).value),
            participants_notified=dto.participants_notified,
            warnings=warnings,
        )


class EventCancelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: EventOrganizerView
    counted_in_reputation: bool

    @classmethod
    def from_dto(cls, dto: EventCancelResult) -> EventCancelResponse:
        return cls(
            event=EventOrganizerView.from_dto(dto.page),
            counted_in_reputation=dto.counted_in_reputation,
        )


# events.admin.yaml (story 14-16)

AdminReviewReasonValue = Literal[
    "pilot", "two_person", "gender_restricted", "stop_word_ambiguous", "stop_word_auto_hidden"
]
AdminActorKindValue = Literal["organizer", "moderator", "system"]


def _admin_address(text: str, point: EventGeoPoint) -> Address:
    return Address(text=text, point=GeoPoint(lat=point.latitude, lng=point.longitude))


class AdminEventListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    title: str = Field(..., min_length=5, max_length=80)
    type: EventType
    state: EventState
    category: CatalogItem
    organizer: PersonRef
    start_at: datetime
    end_at: datetime
    capacity: int = Field(..., ge=2, description="Includes the Organizer.")
    going_count: int = Field(..., ge=0, description="Going participants, the Organizer excluded.")
    always_review: bool
    post_review_flagged: bool
    review_due_at: datetime | None
    removed_at: datetime | None
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminEventListItemDto) -> AdminEventListItem:
        event = dto.event
        return cls(
            event_id=event.id,
            title=event.title,
            type=event.type,
            state=event.state,
            category=CatalogItem.from_value(dto.category),
            organizer=PersonRef.from_value(dto.organizer),
            start_at=event.start_at,
            end_at=event.end_at,
            capacity=event.capacity,
            going_count=dto.going_count,
            always_review=event.always_review,
            post_review_flagged=event.post_review_flagged,
            review_due_at=event.review_due_at,
            removed_at=event.removed_at,
            created_at=event.created_at,
        )


class AdminEventPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminEventListItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: AdminEventPageDto) -> AdminEventPageResponse:
        return cls(
            items=[AdminEventListItem.from_dto(item) for item in dto.items],
            pagination=build_pagination_meta(
                page=dto.page_number, limit=dto.limit, total_items=dto.total_items
            ),
        )


class AdminEventLocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    place_id: UUID | None
    address: Address


class AdminEventMeetingPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: Address
    note: str | None = Field(..., max_length=200)


class AdminEventRestriction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    age_min: int | None = Field(..., ge=18)
    age_max: int | None = Field(..., ge=18)
    gender: Literal["female", "male"] | None
    justification: str = Field(..., description="Localized justification label.")

    @classmethod
    def from_entity(cls, restriction: EventRestrictionEntity) -> AdminEventRestriction:
        justification = restriction.justification
        return cls(
            age_min=restriction.age_min,
            age_max=restriction.age_max,
            gender=None if restriction.gender is None else restriction.gender.value,
            justification=""
            if justification is None
            else translate(f"event_restriction_justification_{justification.value}"),
        )


class AdminEventReview(BaseModel):
    """Review routing (BRQ-04 S4, S5; BRQ-13 R1, R3, R4, A1)."""

    model_config = ConfigDict(extra="forbid")

    reasons: list[AdminReviewReasonValue]
    always_review: bool
    requested_at: datetime | None
    target_due_at: datetime | None
    due_at: datetime | None
    post_review_flagged: bool
    review_case_id: UUID | None = Field(
        ..., description="Open event_review case in reports, when any."
    )


class AdminEventCancellation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: str = Field(..., max_length=32)
    reason_text: str | None = Field(..., max_length=500)
    cancelled_by: AdminActorKindValue
    counted_in_reputation: bool
    cancelled_at: datetime


class AdminEventTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_state: EventState | None
    to_state: EventState
    actor_kind: AdminActorKindValue
    actor_id: UUID | None
    case_id: UUID | None
    reason: str | None = Field(..., max_length=1000)
    created_at: datetime

    @classmethod
    def from_entity(cls, transition: EventStateTransition) -> AdminEventTransition:
        return cls(
            from_state=transition.from_state,
            to_state=transition.to_state,
            actor_kind=transition.actor_kind.value,
            actor_id=transition.actor_id,
            case_id=transition.case_id,
            reason=transition.reason,
            created_at=transition.created_at,
        )


class AdminEventChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    changed_fields: list[Annotated[str, Field(max_length=32)]]
    changed_at: datetime
    within_two_hours_of_start: bool
    counted_as_cancellation: bool

    @classmethod
    def from_entity(cls, change: EventChange) -> AdminEventChange:
        return cls(
            changed_fields=list(change.changed_fields),
            changed_at=change.changed_at,
            within_two_hours_of_start=change.within_two_hours_of_start,
            counted_as_cancellation=change.counted_as_cancellation,
        )


class AdminEventCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    going_count: int = Field(..., ge=0)
    confirmed_count: int = Field(..., ge=0)
    waitlist_count: int = Field(..., ge=0)
    pending_count: int = Field(..., ge=0)


class AdminEventResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    title: str = Field(..., min_length=5, max_length=80)
    description: str = Field(..., min_length=20, max_length=2000)
    type: EventType
    state: EventState
    category: CatalogItem
    languages: list[EventLanguage]
    city: CatalogItem
    district: CatalogItem | None
    start_at: datetime
    end_at: datetime
    location: AdminEventLocation
    meeting_point: AdminEventMeetingPoint | None
    capacity: int = Field(..., ge=2, description="Includes the Organizer.")
    join_policy: Literal["open", "approval"]
    restriction: AdminEventRestriction | None
    photos: list[MediaImage] = Field(
        ..., max_length=5, description="Signed URLs, hidden photos included."
    )
    organizer: PersonRef
    counts: AdminEventCounts
    review: AdminEventReview
    return_reason: str | None = Field(..., max_length=1000)
    hidden_reason: str | None = Field(..., max_length=1000)
    removed_at: datetime | None
    cancellation: AdminEventCancellation | None
    recording_status: RecordingStatus
    first_published_at: datetime | None
    review_round: int = Field(..., ge=0)
    unpublished_by_account_status: bool
    created_at: datetime
    transitions: list[AdminEventTransition]
    changes: list[AdminEventChange]

    @classmethod
    def from_dto(cls, dto: AdminEventCardDto) -> AdminEventResponse:
        event = dto.event
        meeting = event.meeting_point
        cancellation = event.cancellation
        return cls(
            event_id=event.id,
            title=event.title,
            description=event.description,
            type=event.type,
            state=event.state,
            category=CatalogItem.from_value(dto.category),
            languages=list(event.languages),
            city=CatalogItem.from_value(dto.city),
            district=None if dto.district is None else CatalogItem.from_value(dto.district),
            start_at=event.start_at,
            end_at=event.end_at,
            location=AdminEventLocation(
                place_id=event.location_place_id,
                address=_admin_address(event.location_address, event.location_point),
            ),
            meeting_point=None
            if meeting is None
            else AdminEventMeetingPoint(
                address=_admin_address(meeting.address, meeting.point), note=meeting.note
            ),
            capacity=event.capacity,
            join_policy=event.join_policy.value,
            restriction=None
            if event.restriction is None
            else AdminEventRestriction.from_entity(event.restriction),
            photos=[MediaImage.from_value(photo) for photo in dto.photos],
            organizer=PersonRef.from_value(dto.organizer),
            counts=AdminEventCounts(
                going_count=dto.counts.going_count,
                confirmed_count=dto.counts.confirmed_count,
                waitlist_count=dto.counts.waitlist_count,
                pending_count=dto.counts.pending_count,
            ),
            review=AdminEventReview(
                reasons=[reason.value for reason in event.review_reasons or ()],
                always_review=event.always_review,
                requested_at=event.review_requested_at,
                target_due_at=event.review_target_due_at,
                due_at=event.review_due_at,
                post_review_flagged=event.post_review_flagged,
                review_case_id=dto.review_case_id,
            ),
            return_reason=event.return_reason,
            hidden_reason=event.hidden_reason,
            removed_at=event.removed_at,
            cancellation=None
            if cancellation is None
            else AdminEventCancellation(
                reason_code=cancellation.reason_code.value,
                reason_text=cancellation.reason_text,
                cancelled_by=cancellation.cancelled_by.value,
                counted_in_reputation=bool(cancellation.counted),
                cancelled_at=cancellation.cancelled_at,
            ),
            recording_status=dto.recording_status,
            first_published_at=event.first_published_at,
            review_round=event.review_round,
            unpublished_by_account_status=event.unpublished_by_account_status,
            created_at=event.created_at,
            transitions=[AdminEventTransition.from_entity(item) for item in dto.transitions],
            changes=[AdminEventChange.from_entity(item) for item in dto.changes],
        )
