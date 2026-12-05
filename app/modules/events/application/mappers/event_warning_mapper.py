from datetime import datetime, timedelta

from app.common.contracts.place_catalog import PlaceAvailabilityStatus
from app.modules.events.application.dto import EventPageDto, EventWarningDto
from app.modules.events.domain.enums import EventWarningCode

SOON_START = timedelta(minutes=60)
_WARNING_BY_AVAILABILITY = {
    PlaceAvailabilityStatus.CLOSED: EventWarningCode.PLACE_CLOSED_AT_EVENT_TIME,
    PlaceAvailabilityStatus.CLOSED_FOR_SEASON: EventWarningCode.PLACE_CLOSED_FOR_SEASON,
}


def to_warnings(page: EventPageDto, now: datetime) -> tuple[EventWarningDto, ...]:
    """The non-blocking warnings of a saved event: a catalog place that is closed at the event
    time or for the season, and a start within 60 minutes (BRQ-04 A3, A19, AC17)."""
    warnings: list[EventWarningDto] = []
    place = page.location.place
    if place is not None:
        code = _WARNING_BY_AVAILABILITY.get(place.hours.availability)
        if code is not None:
            warnings.append(EventWarningDto(code=code, place_hours=place.hours))
    if page.event.start_at - now <= SOON_START:
        warnings.append(
            EventWarningDto(code=EventWarningCode.START_WITHIN_60_MINUTES, place_hours=None)
        )
    return tuple(warnings)
