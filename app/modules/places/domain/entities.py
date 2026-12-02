from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, time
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
