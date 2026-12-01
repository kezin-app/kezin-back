from dataclasses import replace
from datetime import datetime, timedelta

from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.media import MediaImageValue
from app.common.contracts.place_catalog import PlaceAvailabilityStatus
from app.common.exceptions.base import InvalidDependencyStateError
from app.modules.events.application.dto import (
    EventAttributesDto,
    EventLocationDto,
    EventOrganizerCancellationDto,
    EventOrganizerDto,
    EventOrganizerViewDto,
    EventParticipationCountsDto,
    EventPlaceCardDto,
    EventReviewInfoDto,
    EventViewReaders,
    EventWarningDto,
    PlaceHoursDto,
)
from app.modules.events.domain.entities import Event
from app.modules.events.domain.enums import ActorKind, EventState, EventWarningCode
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository
from app.modules.events.domain.rules.author_actions import available_author_actions
from app.modules.events.domain.rules.cancellation_counting import counts_as_cancellation
from app.modules.events.domain.rules.review_deadlines import ALMATY

SOON_START = timedelta(minutes=60)
_WARNING_BY_AVAILABILITY = {
    PlaceAvailabilityStatus.CLOSED: EventWarningCode.PLACE_CLOSED_AT_EVENT_TIME,
    PlaceAvailabilityStatus.CLOSED_FOR_SEASON: EventWarningCode.PLACE_CLOSED_FOR_SEASON,
}


async def build_event_organizer_view(
    event: Event,
    *,
    language: str,
    now: datetime,
    repository: EventLifecycleRepository,
    readers: EventViewReaders,
) -> EventOrganizerViewDto:
    """The author's view of one event, assembled from the module's rows and the read ports.

    It reads and never writes. Photos the media module does not return (not ready, hidden) are
    left out, and the alt text shown is the one the organizer gave this event (BRQ-04 A17).
    """
    counts = (await readers.membership.get_counts([event.id])).get(event.id)
    joined_count = 0 if counts is None else counts.going_count
    confirmed_count = 0 if counts is None else counts.confirmed_count
    seats_left = max(event.capacity - 1 - joined_count, 0) if counts is None else counts.seats_left
    hours = await _place_hours(event, readers, language)
    warnings = _warnings(event, hours, now)
    return EventOrganizerViewDto(
        event_id=event.id,
        type=event.type,
        state=event.state,
        title=event.title,
        description=event.description,
        category=await _category(event, readers, language),
        languages=event.languages,
        start_at=event.start_at,
        end_at=event.end_at,
        location=await _location(event, hours, readers, language),
        meeting_point=event.meeting_point,
        capacity=event.capacity,
        joined_count=joined_count,
        seats_left=seats_left,
        is_full=seats_left == 0,
        join_policy=event.join_policy,
        restriction=event.restriction,
        attributes=EventAttributesDto(
            skill_level=event.skill_level, equipment=event.equipment, cost=event.cost
        ),
        photos=await _photos(event, repository, readers),
        organizer=await _organizer(event, readers),
        cancellation=_cancellation(event),
        participation_counts=EventParticipationCountsDto(
            confirmed_count=confirmed_count,
            unconfirmed_count=0 if counts is None else counts.unconfirmed_count,
            pending_count=0 if counts is None else counts.pending_count,
            waitlist_count=0 if counts is None else counts.waitlist_count,
        ),
        available_actions=available_author_actions(
            event_type=event.type,
            state=event.state,
            first_published_at=event.first_published_at,
            start_at=event.start_at,
            end_at=event.end_at,
            now=now,
        ),
        review=_review(event),
        return_reason=event.return_reason,
        hidden_reason=event.hidden_reason,
        join_policy_adjusted=event.join_policy_adjusted,
        cancellation_counts_in_reputation=_counts_in_reputation(
            event, joined_count, confirmed_count, now
        ),
        warnings=warnings,
        first_published_at=event.first_published_at,
        created_at=event.created_at,
        updated_at=event.updated_at,
    )


async def _category(event: Event, readers: EventViewReaders, language: str) -> CatalogItemValue:
    categories = await readers.catalogs.get_categories([event.category_id], language)
    return _required(categories.get(event.category_id), "catalog_category")


async def _location(
    event: Event, hours: PlaceHoursDto | None, readers: EventViewReaders, language: str
) -> EventLocationDto:
    cities = await readers.catalogs.get_cities([event.city_id], language)
    district = None
    if event.district_id is not None:
        districts = await readers.catalogs.get_districts([event.district_id], language)
        district = districts.get(event.district_id)
    return EventLocationDto(
        address=event.location_address,
        point=event.location_point,
        city=_required(cities.get(event.city_id), "catalog_city"),
        district=district,
        place=await _place_card(event, hours, readers, language),
    )


async def _place_card(
    event: Event, hours: PlaceHoursDto | None, readers: EventViewReaders, language: str
) -> EventPlaceCardDto | None:
    if event.location_place_id is None or hours is None:
        return None
    places = await readers.places.get_places([event.location_place_id], language)
    place = places.get(event.location_place_id)
    if place is None:
        return None
    cover: MediaImageValue | None = None
    if place.cover_media_id is not None:
        covers = await readers.media.get_images([place.cover_media_id])
        cover = covers.get(place.cover_media_id)
    return EventPlaceCardDto(
        place_id=place.place_id,
        name=place.name,
        kind=place.kind,
        kind_label=place.kind_label,
        cover=cover,
        hours=hours,
    )


async def _place_hours(
    event: Event, readers: EventViewReaders, language: str
) -> PlaceHoursDto | None:
    if event.location_place_id is None:
        return None
    on_date = event.start_at.astimezone(ALMATY).date()
    day = await readers.places.get_day_hours(event.location_place_id, on_date, language)
    availability = await readers.places.check_availability(
        event.location_place_id, event.start_at, event.end_at
    )
    return PlaceHoursDto(
        date=day.date,
        is_closed=day.is_closed,
        intervals=day.intervals,
        access_note=day.access_note,
        availability=availability,
        checked_at=day.checked_at,
    )


def _warnings(
    event: Event, hours: PlaceHoursDto | None, now: datetime
) -> tuple[EventWarningDto, ...]:
    warnings: list[EventWarningDto] = []
    if hours is not None:
        code = _WARNING_BY_AVAILABILITY.get(hours.availability)
        if code is not None:
            warnings.append(EventWarningDto(code=code, place_hours=hours))
    if event.start_at - now <= SOON_START:
        warnings.append(
            EventWarningDto(code=EventWarningCode.START_WITHIN_60_MINUTES, place_hours=None)
        )
    return tuple(warnings)


async def _photos(
    event: Event, repository: EventLifecycleRepository, readers: EventViewReaders
) -> tuple[MediaImageValue, ...]:
    rows = await repository.list_photos(event.id)
    if not rows:
        return ()
    images = await readers.media.get_images([row.media_id for row in rows])
    return tuple(
        replace(images[row.media_id], alt_text=row.alt_text)
        for row in rows
        if row.media_id in images
    )


async def _organizer(event: Event, readers: EventViewReaders) -> EventOrganizerDto:
    organizer_id = event.organizer_id
    people = await readers.people.get_person_refs([organizer_id])
    person = _required(people.get(organizer_id), "person_reader")
    event_stats = (await readers.organizer_stats.get_stats([organizer_id])).get(organizer_id)
    attendance = (await readers.attendance_stats.get_profile_stats([organizer_id])).get(
        organizer_id
    )
    has_record = attendance is not None and attendance.recorded_events_held > 0
    return EventOrganizerDto(
        person=person,
        events_created=0 if event_stats is None else event_stats.events_created,
        events_attended=0 if attendance is None else attendance.events_attended,
        attendance_rate_percent=None if attendance is None else attendance.attendance_rate_percent,
        cancellations_90d=event_stats.cancellations_90d if event_stats and has_record else None,
        force_majeure_cancellations_90d=event_stats.force_majeure_cancellations_90d
        if event_stats and has_record
        else None,
    )


def _cancellation(event: Event) -> EventOrganizerCancellationDto | None:
    cancellation = event.cancellation
    if cancellation is None:
        return None
    return EventOrganizerCancellationDto(
        cancelled_at=cancellation.cancelled_at,
        reason_code=cancellation.reason_code,
        reason_text=cancellation.reason_text,
        cancelled_by=cancellation.cancelled_by,
        counted_in_reputation=bool(cancellation.counted),
    )


def _review(event: Event) -> EventReviewInfoDto | None:
    if event.state not in (EventState.UNDER_REVIEW, EventState.HIDDEN):
        return None
    if not event.review_reasons or event.review_requested_at is None or event.review_due_at is None:
        return None
    return EventReviewInfoDto(
        reasons=event.review_reasons,
        requested_at=event.review_requested_at,
        due_at=event.review_due_at,
    )


def _counts_in_reputation(
    event: Event, joined_count: int, confirmed_count: int, now: datetime
) -> bool:
    if event.cancellation is not None:
        return bool(event.cancellation.counted)
    return counts_as_cancellation(
        state=event.state,
        cancelled_by=ActorKind.ORGANIZER,
        joined_count=joined_count,
        confirmed_count=confirmed_count,
        start_at=event.start_at,
        now=now,
    )


def _required[Value](value: Value | None, dependency: str) -> Value:
    if value is None:
        raise InvalidDependencyStateError(dependency)
    return value
