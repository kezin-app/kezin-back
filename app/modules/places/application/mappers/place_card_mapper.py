"""Place records to the card values of `places_list_places` and `places_get_place`.

Pure: every lookup (images, catalog names, event counts, hours exceptions) is loaded by the use
case and passed in. Hours and availability come from the pure rules of the domain.
"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from uuid import UUID

from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.media import MediaImageValue
from app.modules.places.application.dto import (
    AccessRuleDto,
    AddressDto,
    DayHoursDto,
    PlaceCardDto,
    TimeIntervalDto,
)
from app.modules.places.application.texts.place_kind_labels_text import place_kind_labels_text
from app.modules.places.domain.entities import HoursException, Interval, PlacePhoto, PlaceRecord
from app.modules.places.domain.enums import PlaceKind
from app.modules.places.domain.rules.availability import nature_availability, venue_availability
from app.modules.places.domain.rules.localized_text import localized_name, localized_text
from app.modules.places.domain.rules.opening_hours import (
    LOCAL_ZONE,
    MIDNIGHT,
    day_hours,
    parse_weekly_hours,
)
from app.modules.places.domain.rules.season import season_window


def format_time(value: time, *, closes: bool = False) -> str:
    """`HH:MM`; a closing time of midnight is written `24:00` (end of day)."""
    if closes and value == MIDNIGHT:
        return "24:00"
    return f"{value.hour:02d}:{value.minute:02d}"


def interval_dto(interval: Interval) -> TimeIntervalDto:
    return TimeIntervalDto(
        opens=format_time(interval.opens), closes=format_time(interval.closes, closes=True)
    )


def to_local(value: datetime) -> datetime:
    return value.astimezone(LOCAL_ZONE).replace(tzinfo=None)


def exception_window(
    on_date: date | None, start_at: datetime | None, end_at: datetime | None
) -> tuple[date, date] | None:
    """The dates whose exceptions the hours and the availability need, or None when neither was
    asked for."""
    dates: list[date] = []
    if on_date is not None:
        dates += [on_date - timedelta(days=1), on_date]
    if start_at is not None and end_at is not None:
        dates += [
            to_local(start_at).date() - timedelta(days=1),
            to_local(end_at).date() + timedelta(days=1),
        ]
    return (min(dates), max(dates)) if dates else None


def day_hours_dto(
    record: PlaceRecord,
    on_date: date,
    language: str,
    exceptions: Mapping[date, HoursException],
) -> DayHoursDto | None:
    """The hours of a venue on a date; None for a nature place or a venue with no hours data."""
    if record.kind != PlaceKind.VENUE:
        return None
    weekly = parse_weekly_hours(record.opening_hours)
    hours = day_hours(on_date, weekly or {}, exceptions)
    if weekly is None and not hours.is_exception:
        return None
    return DayHoursDto(
        on_date=on_date,
        is_closed=hours.is_closed,
        intervals=tuple(interval_dto(interval) for interval in hours.intervals),
        is_exception=hours.is_exception,
        note=localized_text(hours.note, language),
    )


def access_rule_dto(record: PlaceRecord, language: str) -> AccessRuleDto | None:
    if record.kind != PlaceKind.NATURE:
        return None
    return AccessRuleDto(
        season_text=localized_text(record.access_season_text, language),
        season_start=record.access_season_start,
        season_end=record.access_season_end,
        entry_text=localized_text(record.access_entry_text, language),
        pass_required=record.access_pass_required,
    )


def availability_value(
    record: PlaceRecord,
    start_at: datetime,
    end_at: datetime,
    exceptions: Mapping[date, HoursException],
) -> str:
    start, end = to_local(start_at), to_local(end_at)
    if record.kind == PlaceKind.NATURE:
        window = season_window(record.access_season_start, record.access_season_end)
        return nature_availability(start, end, window).value
    weekly = parse_weekly_hours(record.opening_hours)
    return venue_availability(start, end, weekly, exceptions).value


def cover_image(
    cover: PlacePhoto | None, images: Mapping[UUID, MediaImageValue], language: str
) -> MediaImageValue | None:
    """The cover as a media image whose alt text is the place's own (`place_photos.alt_text`)."""
    if cover is None:
        return None
    image = images.get(cover.media_id)
    if image is None:
        return None
    return replace(image, alt_text=localized_text(cover.alt_text, language))


def place_card(
    record: PlaceRecord,
    *,
    language: str,
    cover: MediaImageValue | None,
    city: CatalogItemValue,
    district: CatalogItemValue | None,
    upcoming_events_count: int,
    on_date: date | None,
    start_at: datetime | None,
    end_at: datetime | None,
    exceptions: Mapping[date, HoursException],
) -> PlaceCardDto:
    return PlaceCardDto(
        place_id=record.id,
        name=localized_name(record.name_ru, record.name_kk, record.name_en, language),
        kind=record.kind,
        subtype=record.subtype,
        kind_label=place_kind_labels_text(record.kind, record.subtype, language),
        cover=cover,
        city=city,
        district=district,
        address=AddressDto(text=record.address, lat=record.lat, lng=record.lng),
        short_description=localized_text(record.short_description, language),
        hours_on_date=(
            day_hours_dto(record, on_date, language, exceptions) if on_date is not None else None
        ),
        access=access_rule_dto(record, language),
        availability=(
            availability_value(record, start_at, end_at, exceptions)
            if start_at is not None and end_at is not None
            else None
        ),
        checked_at=record.checked_at,
        upcoming_events_count=upcoming_events_count,
    )
