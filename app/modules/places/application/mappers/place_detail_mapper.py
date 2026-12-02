"""Place details: weekly hours, exceptions and photos on top of the card values."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from uuid import UUID

from app.common.contracts.media import MediaImageValue
from app.modules.places.application.dto import HoursExceptionDto, WeeklyHoursDto
from app.modules.places.application.mappers.place_card_mapper import interval_dto
from app.modules.places.domain.entities import HoursException, PlacePhoto, PlaceRecord
from app.modules.places.domain.enums import PlaceKind
from app.modules.places.domain.rules.localized_text import localized_text
from app.modules.places.domain.rules.opening_hours import parse_weekly_hours


def weekly_hours_dto(record: PlaceRecord) -> WeeklyHoursDto | None:
    """The weekly hours of a venue; None for a nature place or a venue with no hours data."""
    if record.kind != PlaceKind.VENUE:
        return None
    weekly = parse_weekly_hours(record.opening_hours)
    if weekly is None:
        return None
    return WeeklyHoursDto(
        days=tuple(tuple(interval_dto(item) for item in weekly[day]) for day in range(7))
    )


def hours_exceptions_dto(
    exceptions: Sequence[HoursException], language: str
) -> tuple[HoursExceptionDto, ...]:
    return tuple(
        HoursExceptionDto(
            on_date=exception.on_date,
            is_closed=exception.is_closed,
            intervals=tuple(interval_dto(item) for item in exception.intervals),
            note=localized_text(exception.note, language),
        )
        for exception in exceptions
    )


def photo_images(
    photos: Sequence[PlacePhoto], images: Mapping[UUID, MediaImageValue], language: str
) -> tuple[MediaImageValue, ...]:
    """Photos in position order; hidden or unready images (absent from `images`) are dropped.
    The alt text is the place's own (`place_photos.alt_text`), `ru` when the language is empty."""
    return tuple(
        replace(images[photo.media_id], alt_text=localized_text(photo.alt_text, language))
        for photo in sorted(photos, key=lambda item: item.position)
        if photo.media_id in images
    )
