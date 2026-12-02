from __future__ import annotations

import datetime as dt
from datetime import datetime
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

from app.common.localization.service import translate
from app.common.responses.address import Address
from app.common.responses.catalog_item import CatalogItem
from app.common.responses.person_ref import MediaImage, PersonRef
from app.modules.events.application.dto import (
    CreateEventCommand,
    EventAttributesChoice,
    EventCancelResult,
    EventLocationChoice,
    EventLocationDto,
    EventOrganizerCancellationDto,
    EventOrganizerDto,
    EventOrganizerViewDto,
    EventParticipationCountsDto,
    EventPhotoChoice,
    EventPlaceCardDto,
    EventPublishResult,
    EventReviewInfoDto,
    EventUpdateResult,
    EventWarningDto,
    PlaceHoursDto,
    UpdateEventCommand,
)
from app.modules.events.domain.entities import EventCost, GeoPoint, MeetingPoint
from app.modules.events.domain.entities import EventRestriction as EventRestrictionEntity
from app.modules.events.domain.enums import (
    ActorKind,
    AuthorAction,
    CancelReasonCode,
    EventLanguage,
    EventState,
    EventType,
    EventWarningCode,
    JoinPolicy,
    RestrictionGender,
    RestrictionJustification,
    ReviewReason,
    SkillLevel,
    UpdateOutcome,
)

# Contract schemas of events.yaml for the write operations; class names match the component
# names. The enums are inlined with the values of the contract's components.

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


class EventReviewReasonCode(StrEnum):
    PILOT_PRE_REVIEW = "pilot_pre_review"
    POST_PUBLICATION_REVIEW = "post_publication_review"
    TWO_PERSON_PUBLIC_EVENT = "two_person_public_event"
    GENDER_RESTRICTION = "gender_restriction"
    AMBIGUOUS_STOP_WORD_MATCH = "ambiguous_stop_word_match"


_REVIEW_REASON_CODES = {
    ReviewReason.PILOT: EventReviewReasonCode.PILOT_PRE_REVIEW,
    ReviewReason.TWO_PERSON: EventReviewReasonCode.TWO_PERSON_PUBLIC_EVENT,
    ReviewReason.GENDER_RESTRICTED: EventReviewReasonCode.GENDER_RESTRICTION,
    ReviewReason.STOP_WORD_AMBIGUOUS: EventReviewReasonCode.AMBIGUOUS_STOP_WORD_MATCH,
    ReviewReason.STOP_WORD_AUTO_HIDDEN: EventReviewReasonCode.POST_PUBLICATION_REVIEW,
}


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
            else GeoPoint(latitude=self.address.point.lat, longitude=self.address.point.lng),
        )


class EventMeetingPointInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: Address
    note: str | None = Field(..., min_length=1, max_length=200)

    def to_entity(self) -> MeetingPoint:
        return MeetingPoint(
            address=self.address.text,
            point=GeoPoint(latitude=self.address.point.lat, longitude=self.address.point.lng),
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
    alt_text: str = Field(..., min_length=1, max_length=120)

    def to_choice(self) -> EventPhotoChoice:
        return EventPhotoChoice(media_id=self.media_id, alt_text=self.alt_text)


class EventCostOutside(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_kzt: int = Field(..., ge=0)
    covers: str = Field(..., min_length=1, max_length=200)
    how_paid: str | None = Field(..., min_length=1, max_length=200)

    @classmethod
    def from_entity(cls, cost: EventCost) -> EventCostOutside:
        return cls(amount_kzt=cost.amount_kzt, covers=cost.covers, how_paid=cost.how_paid)

    def to_entity(self) -> EventCost:
        return EventCost(amount_kzt=self.amount_kzt, covers=self.covers, how_paid=self.how_paid)


class EventAttributesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_level: EventSkillLevel | None = None
    equipment: str | None = Field(default=None, min_length=1, max_length=300)
    cost_outside: EventCostOutside | None = None

    def to_choice(self) -> EventAttributesChoice:
        return EventAttributesChoice(
            skill_level=None if self.skill_level is None else SkillLevel(self.skill_level.value),
            equipment=self.equipment,
            cost=None if self.cost_outside is None else self.cost_outside.to_entity(),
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
    model_config = ConfigDict(extra="forbid")

    opens: str = Field(..., pattern=r"^([01]\d|2[0-4]):[0-5]\d$")
    closes: str = Field(..., pattern=r"^([01]\d|2[0-4]):[0-5]\d$")


class EventPlaceHours(BaseModel):
    """Hours of the place on the event date, not today (BRQ-04 S7.6, AC18, R14, A20)."""

    model_config = ConfigDict(extra="forbid")

    date: dt.date
    is_closed: bool
    intervals: list[EventTimeInterval]
    access_note: str | None = Field(..., min_length=1, max_length=300)
    availability: Literal["open", "closed", "closed_for_season", "unknown"]
    checked_at: dt.date | None

    @classmethod
    def from_dto(cls, dto: PlaceHoursDto) -> EventPlaceHours:
        return cls(
            date=dto.date,
            is_closed=dto.is_closed,
            intervals=[
                EventTimeInterval(
                    opens=interval.opens.strftime("%H:%M"), closes=interval.closes.strftime("%H:%M")
                )
                for interval in dto.intervals
            ],
            access_note=dto.access_note,
            availability=dto.availability.value,
            checked_at=dto.checked_at,
        )


class EventPlaceCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    place_id: UUID
    name: str = Field(..., min_length=1, max_length=120)
    kind: Literal["nature", "venue"]
    kind_label: str = Field(..., min_length=1, max_length=80)
    cover: MediaImage | None
    hours: EventPlaceHours

    @classmethod
    def from_dto(cls, dto: EventPlaceCardDto) -> EventPlaceCard:
        return cls(
            place_id=dto.place_id,
            name=dto.name,
            kind="nature" if dto.kind == "nature" else "venue",
            kind_label=dto.kind_label,
            cover=None if dto.cover is None else MediaImage.from_value(dto.cover),
            hours=EventPlaceHours.from_dto(dto.hours),
        )


class EventLocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: Address
    city: CatalogItem
    district: CatalogItem | None
    place: EventPlaceCard | None

    @classmethod
    def from_dto(cls, dto: EventLocationDto) -> EventLocation:
        return cls(
            address=_address(dto.address, dto.point),
            city=CatalogItem.from_value(dto.city),
            district=None if dto.district is None else CatalogItem.from_value(dto.district),
            place=None if dto.place is None else EventPlaceCard.from_dto(dto.place),
        )


class EventMeetingPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: Address
    note: str | None = Field(..., min_length=1, max_length=200)

    @classmethod
    def from_entity(cls, meeting_point: MeetingPoint) -> EventMeetingPoint:
        return cls(
            address=_address(meeting_point.address, meeting_point.point), note=meeting_point.note
        )


class EventRestriction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    age_min: int | None = Field(..., ge=18, le=120)
    age_max: int | None = Field(..., ge=18, le=120)
    gender: EventGender | None
    justification: RestrictionJustification
    label: str = Field(..., min_length=1, max_length=60)
    justification_text: str = Field(..., min_length=1, max_length=120)

    @classmethod
    def from_entity(cls, restriction: EventRestrictionEntity) -> EventRestriction:
        justification = (
            restriction.justification or RestrictionJustification.COMFORT_AND_TRUST_IN_GROUP
        )
        return cls(
            age_min=restriction.age_min,
            age_max=restriction.age_max,
            gender=None if restriction.gender is None else EventGender(restriction.gender.value),
            justification=justification,
            label=_restriction_label(restriction),
            justification_text=translate(f"event_justification_{justification.value}"),
        )


class EventAttributes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_level: EventSkillLevel | None
    equipment: str | None = Field(..., min_length=1, max_length=300)
    cost_outside: EventCostOutside | None


class EventOrganizer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    person: PersonRef
    is_commercial: bool
    events_created: int = Field(..., ge=0)
    events_attended: int = Field(..., ge=0)
    attendance_rate_percent: int | None = Field(..., ge=0, le=100)
    cancellations_90d: int | None = Field(..., ge=0)
    force_majeure_cancellations_90d: int | None = Field(..., ge=0)

    @classmethod
    def from_dto(cls, dto: EventOrganizerDto) -> EventOrganizer:
        return cls(
            person=PersonRef.from_value(dto.person),
            is_commercial=dto.person.is_commercial,
            events_created=dto.events_created,
            events_attended=dto.events_attended,
            attendance_rate_percent=dto.attendance_rate_percent,
            cancellations_90d=dto.cancellations_90d,
            force_majeure_cancellations_90d=dto.force_majeure_cancellations_90d,
        )


class EventOrganizerCancellation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cancelled_at: datetime
    reason_code: CancelReasonCode
    reason_label: str = Field(..., min_length=1, max_length=120)
    reason_text: str | None = Field(..., min_length=1, max_length=500)
    cancelled_by: ActorKind
    counted_in_reputation: bool

    @classmethod
    def from_dto(cls, dto: EventOrganizerCancellationDto) -> EventOrganizerCancellation:
        return cls(
            cancelled_at=dto.cancelled_at,
            reason_code=dto.reason_code,
            reason_label=translate(f"event_cancel_reason_{dto.reason_code.value}"),
            reason_text=dto.reason_text,
            cancelled_by=dto.cancelled_by,
            counted_in_reputation=dto.counted_in_reputation,
        )


class EventParticipationCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed_count: int = Field(..., ge=0)
    unconfirmed_count: int = Field(..., ge=0)
    pending_count: int = Field(..., ge=0)
    waitlist_count: int = Field(..., ge=0)

    @classmethod
    def from_dto(cls, dto: EventParticipationCountsDto) -> EventParticipationCounts:
        return cls(
            confirmed_count=dto.confirmed_count,
            unconfirmed_count=dto.unconfirmed_count,
            pending_count=dto.pending_count,
            waitlist_count=dto.waitlist_count,
        )


class EventReviewInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reasons: list[EventReviewReasonCode] = Field(..., min_length=1)
    requested_at: datetime
    due_at: datetime

    @classmethod
    def from_dto(cls, dto: EventReviewInfoDto) -> EventReviewInfo:
        return cls(
            reasons=[_REVIEW_REASON_CODES[reason] for reason in dto.reasons],
            requested_at=dto.requested_at,
            due_at=dto.due_at,
        )


class EventWarning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: EventWarningCode
    message: str = Field(..., min_length=1, max_length=300)
    place_hours: EventPlaceHours | None

    @classmethod
    def from_dto(cls, dto: EventWarningDto) -> EventWarning:
        return cls(
            code=dto.code,
            message=translate(f"event_warning_{dto.code.value}"),
            place_hours=None
            if dto.place_hours is None
            else EventPlaceHours.from_dto(dto.place_hours),
        )


class EventOrganizerView(BaseModel):
    """The author's view: everything plus counts, actions, review and moderation state."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    audience: Literal["organizer"]
    type: EventType
    state: EventState
    title: str = Field(..., min_length=5, max_length=80)
    description: str = Field(..., min_length=20, max_length=2000)
    category: CatalogItem
    languages: Annotated[
        list[SpokenLanguageValue],
        Field(min_length=1, json_schema_extra={"uniqueItems": True}),
    ]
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
    def from_dto(cls, dto: EventOrganizerViewDto) -> EventOrganizerView:
        return cls(
            event_id=dto.event_id,
            audience="organizer",
            type=dto.type,
            state=dto.state,
            title=dto.title,
            description=dto.description,
            category=CatalogItem.from_value(dto.category),
            languages=[language.value for language in dto.languages],
            start_at=dto.start_at,
            end_at=dto.end_at,
            location=EventLocation.from_dto(dto.location),
            meeting_point=None
            if dto.meeting_point is None
            else EventMeetingPoint.from_entity(dto.meeting_point),
            capacity=dto.capacity,
            joined_count=dto.joined_count,
            seats_left=dto.seats_left,
            is_full=dto.is_full,
            join_policy=dto.join_policy,
            restriction=None
            if dto.restriction is None
            else EventRestriction.from_entity(dto.restriction),
            attributes=EventAttributes(
                skill_level=None
                if dto.attributes.skill_level is None
                else EventSkillLevel(dto.attributes.skill_level.value),
                equipment=dto.attributes.equipment,
                cost_outside=None
                if dto.attributes.cost is None
                else EventCostOutside.from_entity(dto.attributes.cost),
            ),
            photos=[MediaImage.from_value(photo) for photo in dto.photos],
            organizer=EventOrganizer.from_dto(dto.organizer),
            cancellation=None
            if dto.cancellation is None
            else EventOrganizerCancellation.from_dto(dto.cancellation),
            participation_counts=EventParticipationCounts.from_dto(dto.participation_counts),
            available_actions=list(dto.available_actions),
            review=None if dto.review is None else EventReviewInfo.from_dto(dto.review),
            return_reason=dto.return_reason,
            hidden_reason=dto.hidden_reason,
            join_policy_adjusted=dto.join_policy_adjusted,
            cancellation_counts_in_reputation=dto.cancellation_counts_in_reputation,
            warnings=[EventWarning.from_dto(warning) for warning in dto.warnings],
            first_published_at=dto.first_published_at,
            created_at=dto.created_at,
            updated_at=dto.updated_at,
        )


class EventPublishResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: EventOrganizerView
    outcome: Literal["published", "under_review"]
    join_policy_adjusted: bool = Field(..., description="Open was switched to Approval (A5).")
    warnings: list[EventWarning]

    @classmethod
    def from_dto(cls, dto: EventPublishResult) -> EventPublishResponse:
        return cls(
            event=EventOrganizerView.from_dto(dto.event),
            outcome="published" if dto.outcome is EventState.PUBLISHED else "under_review",
            join_policy_adjusted=dto.join_policy_adjusted,
            warnings=[EventWarning.from_dto(warning) for warning in dto.warnings],
        )


def _address(text: str, point: GeoPoint) -> Address:
    return Address.model_validate(
        {"text": text, "point": {"lat": point.latitude, "lng": point.longitude}}
    )


def _restriction_label(restriction: EventRestrictionEntity) -> str:
    parts: list[str] = []
    if restriction.gender is not None:
        parts.append(translate(f"event_restriction_gender_{restriction.gender.value}"))
    age_min, age_max = restriction.age_min, restriction.age_max
    if age_min is not None and age_max is not None:
        parts.append(f"{age_min}–{age_max}")
    elif age_min is not None:
        parts.append(translate("event_restriction_age_from").format(min=age_min))
    elif age_max is not None:
        parts.append(translate("event_restriction_age_up_to").format(max=age_max))
    return ", ".join(parts)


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
        return cls(
            event=EventOrganizerView.from_dto(dto.event),
            outcome=EventUpdateOutcome(UpdateOutcome(dto.outcome).value),
            participants_notified=dto.participants_notified,
            warnings=[EventWarning.from_dto(warning) for warning in dto.warnings],
        )


class EventCancelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: EventOrganizerView
    counted_in_reputation: bool

    @classmethod
    def from_dto(cls, dto: EventCancelResult) -> EventCancelResponse:
        return cls(
            event=EventOrganizerView.from_dto(dto.event),
            counted_in_reputation=dto.counted_in_reputation,
        )
