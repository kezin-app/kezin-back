"""Stored place values to the staff views of `places.admin.yaml`.

Pure. Admin times are shown as stored (`HH:MM`, 24 hours as equal `00:00` values): the admin
schema does not accept `24:00`.
"""

from collections.abc import Mapping, Sequence
from datetime import date
from uuid import UUID

from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.media import MediaImageValue
from app.modules.places.application.dto import (
    AdminAccessDto,
    AdminHoursExceptionDto,
    AdminPlaceDto,
    AdminPlaceListItemDto,
    AdminPlacePhotoDto,
    AdminStaffRefDto,
    TimeIntervalDto,
    WeeklyHoursDto,
)
from app.modules.places.application.mappers.place_card_mapper import format_time
from app.modules.places.domain.entities import (
    AdminPlaceListRow,
    HoursException,
    Interval,
    PlacePhoto,
    PlaceRecord,
    PlaceStamps,
)
from app.modules.places.domain.rules.checked_at import is_not_checked_90_days
from app.modules.places.domain.rules.localized_text import localized_name
from app.modules.places.domain.rules.opening_hours import parse_weekly_hours

LANGUAGES = ("ru", "kk", "en")


def text_map(value: Mapping[str, str] | None) -> dict[str, str | None] | None:
    """A stored `{ru, kk, en}` text with every language present; an empty one is null."""
    if not value:
        return None
    return {language: value.get(language) or None for language in LANGUAGES}


def _interval_dto(interval: Interval) -> TimeIntervalDto:
    return TimeIntervalDto(opens=format_time(interval.opens), closes=format_time(interval.closes))


def admin_weekly_hours(record: PlaceRecord) -> WeeklyHoursDto | None:
    weekly = parse_weekly_hours(record.opening_hours)
    if weekly is None:
        return None
    return WeeklyHoursDto(
        days=tuple(tuple(_interval_dto(item) for item in weekly[day]) for day in range(7))
    )


def admin_exceptions(exceptions: Sequence[HoursException]) -> tuple[AdminHoursExceptionDto, ...]:
    return tuple(
        AdminHoursExceptionDto(
            on_date=item.on_date,
            is_closed=item.is_closed,
            intervals=tuple(_interval_dto(interval) for interval in item.intervals),
            note=text_map(item.note),
        )
        for item in exceptions
    )


def admin_access(record: PlaceRecord) -> AdminAccessDto | None:
    if record.kind != "nature":
        return None
    return AdminAccessDto(
        season_text=text_map(record.access_season_text),
        season_start=record.access_season_start,
        season_end=record.access_season_end,
        entry_text=text_map(record.access_entry_text),
        pass_required=record.access_pass_required,
    )


def admin_photos(
    photos: Sequence[PlacePhoto], images: Mapping[UUID, MediaImageValue]
) -> tuple[AdminPlacePhotoDto, ...]:
    """Photos in position order; an image that is hidden or not ready is left out."""
    return tuple(
        AdminPlacePhotoDto(image=images[photo.media_id], alt_text=text_map(photo.alt_text) or {})
        for photo in sorted(photos, key=lambda item: item.position)
        if photo.media_id in images
    )


def admin_place(
    record: PlaceRecord,
    stamps: PlaceStamps,
    *,
    city: CatalogItemValue,
    district: CatalogItemValue | None,
    exceptions: Sequence[HoursException],
    photos: tuple[AdminPlacePhotoDto, ...],
    categories: tuple[CatalogItemValue, ...],
    staff: Mapping[UUID, AdminStaffRefDto],
    upcoming_events_count: int,
    today: date,
) -> AdminPlaceDto:
    return AdminPlaceDto(
        place_id=record.id,
        state=record.state,
        city=city,
        district=district,
        kind=record.kind,
        subtype=record.subtype,
        names={"ru": record.name_ru, "kk": record.name_kk, "en": record.name_en},
        short_description=text_map(record.short_description),
        description=text_map(record.description),
        address=record.address,
        lat=record.lat,
        lng=record.lng,
        opening_hours=admin_weekly_hours(record) if record.kind == "venue" else None,
        hours_exceptions=admin_exceptions(exceptions),
        access=admin_access(record),
        how_to_get=text_map(record.how_to_get),
        tips=text_map(record.tips),
        photos=photos,
        categories=categories,
        checked_at=record.checked_at,
        not_checked_90_days=is_not_checked_90_days(record.checked_at, today),
        upcoming_events_count=upcoming_events_count,
        archived_at=stamps.archived_at,
        created_by=staff.get(stamps.created_by) if stamps.created_by else None,
        updated_by=staff.get(stamps.updated_by) if stamps.updated_by else None,
        created_at=stamps.created_at,
        updated_at=stamps.updated_at,
    )


def admin_list_item(
    row: AdminPlaceListRow,
    *,
    language: str,
    district: CatalogItemValue | None,
    cover: MediaImageValue | None,
    today: date,
) -> AdminPlaceListItemDto:
    return AdminPlaceListItemDto(
        place_id=row.id,
        name=localized_name(row.name_ru, row.name_kk, row.name_en, language),
        kind=row.kind,
        subtype=row.subtype,
        district=district,
        state=row.state,
        cover=cover,
        checked_at=row.checked_at,
        not_checked_90_days=is_not_checked_90_days(row.checked_at, today),
        updated_at=row.updated_at,
    )
