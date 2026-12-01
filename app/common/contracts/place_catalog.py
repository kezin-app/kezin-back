"""Place catalog port. Owner: places. Consumers: events."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime, time
from enum import StrEnum
from typing import Literal, Protocol
from uuid import UUID


class PlaceAvailabilityStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    CLOSED_FOR_SEASON = "closed_for_season"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class TimeIntervalValue:
    opens: time
    closes: time


@dataclass(frozen=True)
class PlaceDayHoursValue:
    date: Date
    is_closed: bool
    intervals: tuple[TimeIntervalValue, ...]
    access_note: str | None
    checked_at: Date | None


@dataclass(frozen=True)
class PlaceSummary:
    place_id: UUID
    city_id: UUID
    district_id: UUID | None
    kind: Literal["nature", "venue"]
    kind_label: str
    name: str
    address: str
    lat: float
    lng: float
    cover_media_id: UUID | None
    cover_alt_text: str | None
    is_archived: bool


class PlaceNotFound(Exception): ...  # PLACE_NOT_FOUND (404); get_day_hours of an unknown id


class PlaceCatalogReader(Protocol):
    async def get_places(
        self, place_ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, PlaceSummary]: ...

    async def get_day_hours(
        self, place_id: UUID, on_date: Date, language: str
    ) -> PlaceDayHoursValue: ...

    async def check_availability(
        self, place_id: UUID, start_at: datetime, end_at: datetime
    ) -> PlaceAvailabilityStatus: ...
