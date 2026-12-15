from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Interval:
    """One opening interval in local time. `closes <= opens` means it ends after midnight, and
    equal values mean 24 hours; `24:00` is read as `00:00` of the next day."""

    opens: time
    closes: time


@dataclass(frozen=True, slots=True)
class HoursException:
    """A date whose hours replace the weekly hours entirely."""

    on_date: date
    is_closed: bool
    intervals: tuple[Interval, ...]
    note: Mapping[str, str] | None


@dataclass(frozen=True, slots=True)
class SeasonWindow:
    """`MM-DD` start and end, end inclusive; start after end crosses the year end."""

    start: str
    end: str


@dataclass(frozen=True, slots=True)
class DayHours:
    """What one date looks like: the intervals open on it (after-midnight tails included)."""

    on_date: date
    is_closed: bool
    intervals: tuple[Interval, ...]
    is_exception: bool
    note: Mapping[str, str] | None


@dataclass(frozen=True, slots=True)
class PlaceRecord:
    """One place as stored (places.md §2 `places`), without its children. Localized fields keep
    the `{ru, kk, en}` maps; the mappers pick the language."""

    id: UUID
    city_id: UUID
    district_id: UUID | None
    kind: str
    subtype: str
    name_ru: str
    name_kk: str
    name_en: str
    short_description: Mapping[str, str] | None
    description: Mapping[str, str] | None
    address: str
    lat: float
    lng: float
    opening_hours: Mapping[str, Any] | None
    access_season_text: Mapping[str, str] | None
    access_season_start: str | None
    access_season_end: str | None
    access_entry_text: Mapping[str, str] | None
    access_pass_required: bool
    how_to_get: Mapping[str, str] | None
    tips: Mapping[str, str] | None
    checked_at: date | None
    state: str
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class PlacePhoto:
    media_id: UUID
    alt_text: Mapping[str, str]
    position: int


@dataclass(frozen=True, slots=True)
class PlaceFilters:
    """The filters of the public list; active places of one city only."""

    city_id: UUID
    kind: str | None
    category_id: UUID | None
    query: str | None
    language: str


@dataclass(frozen=True, slots=True)
class PlaceStamps:
    """Who and when: the audit columns of a place row (places.md §2 `places`)."""

    archived_at: datetime | None
    created_by: UUID | None
    updated_by: UUID | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class AdminPlaceFilter:
    """The filters of the staff list. Any state; `not_checked` splits places by `stale_before`
    (`checked_at` null or earlier than that date is "not checked for 90 days")."""

    city_id: UUID | None
    district_id: UUID | None
    category_id: UUID | None
    kind: str | None
    state: str | None
    query: str | None
    not_checked: bool | None
    stale_before: date
    language: str


@dataclass(frozen=True, slots=True)
class AdminPlaceListRow:
    id: UUID
    name_ru: str
    name_kk: str
    name_en: str
    kind: str
    subtype: str
    district_id: UUID | None
    state: str
    checked_at: date | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class PlaceDraft:
    """The curated fields of a place as the staff sent them, normalized for storage: texts hold
    `ru` and the other languages only when given; hours are the stored `opening_hours` object."""

    city_id: UUID
    district_id: UUID | None
    kind: str
    subtype: str
    name_ru: str
    name_kk: str
    name_en: str
    short_description: Mapping[str, str] | None
    description: Mapping[str, str] | None
    address: str
    lat: float
    lng: float
    opening_hours: Mapping[str, Any] | None
    hours_exceptions: tuple[HoursException, ...]
    has_access: bool
    access_season_text: Mapping[str, str] | None
    access_season_start: str | None
    access_season_end: str | None
    access_entry_text: Mapping[str, str] | None
    access_pass_required: bool
    how_to_get: Mapping[str, str] | None
    tips: Mapping[str, str] | None
    photos: tuple[PlacePhoto, ...]
    category_ids: tuple[UUID, ...]
    confirm_checked: bool
