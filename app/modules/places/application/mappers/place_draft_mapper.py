"""The staff request body to the draft that is validated and stored. Pure."""

from collections.abc import Mapping
from uuid import UUID

from app.modules.places.application.dto import (
    AdminHoursExceptionDto,
    TimeIntervalDto,
    UpsertPlaceCommand,
    WeeklyHoursDto,
)
from app.modules.places.domain.entities import HoursException, Interval, PlaceDraft, PlacePhoto
from app.modules.places.domain.rules.opening_hours import WEEKDAY_KEYS, parse_time


def clean_text(value: Mapping[str, str | None] | None) -> dict[str, str] | None:
    """The `{ru, kk, en}` map without blank languages and with trimmed values; null when no
    language is left. No machine translation: a missing language stays missing."""
    if not value:
        return None
    cleaned = {
        language: text.strip()
        for language, text in value.items()
        if text is not None and text.strip()
    }
    return cleaned or None


def _intervals(items: tuple[TimeIntervalDto, ...]) -> tuple[Interval, ...]:
    return tuple(
        sorted(
            (Interval(parse_time(item.opens), parse_time(item.closes)) for item in items),
            key=lambda interval: (interval.opens, interval.closes),
        )
    )


def _stored_hours(hours: WeeklyHoursDto | None) -> dict[str, list[dict[str, str]]] | None:
    if hours is None:
        return None
    return {
        key: [
            {"opens": f"{item.opens:%H:%M}", "closes": f"{item.closes:%H:%M}"}
            for item in _intervals(day)
        ]
        for key, day in zip(WEEKDAY_KEYS, hours.days, strict=True)
    }


def _exception(item: AdminHoursExceptionDto) -> HoursException:
    intervals = () if item.is_closed else _intervals(item.intervals)
    return HoursException(item.on_date, item.is_closed, intervals, clean_text(item.note))


def place_draft(command: UpsertPlaceCommand, district_id: UUID | None) -> PlaceDraft:
    """The draft with the resolved district. Texts are trimmed, intervals sorted and exceptions
    ordered by date, so equal input is stored equal (the `checked_at` rule compares them)."""
    access = command.access
    return PlaceDraft(
        city_id=command.city_id,
        district_id=district_id,
        kind=command.kind,
        subtype=command.subtype,
        name_ru=command.names["ru"].strip(),
        name_kk=command.names["kk"].strip(),
        name_en=command.names["en"].strip(),
        short_description=clean_text(command.short_description),
        description=clean_text(command.description),
        address=command.address.strip(),
        lat=command.lat,
        lng=command.lng,
        opening_hours=_stored_hours(command.opening_hours),
        hours_exceptions=tuple(
            sorted((_exception(item) for item in command.hours_exceptions), key=lambda i: i.on_date)
        ),
        has_access=access is not None,
        access_season_text=clean_text(access.season_text) if access else None,
        access_season_start=access.season_start if access else None,
        access_season_end=access.season_end if access else None,
        access_entry_text=clean_text(access.entry_text) if access else None,
        access_pass_required=access.pass_required if access else False,
        how_to_get=clean_text(command.how_to_get),
        tips=clean_text(command.tips),
        photos=tuple(
            PlacePhoto(photo.media_id, clean_text(photo.alt_text) or {}, position)
            for position, photo in enumerate(command.photos)
        ),
        category_ids=tuple(dict.fromkeys(command.category_ids)),
        confirm_checked=command.confirm_checked,
    )
