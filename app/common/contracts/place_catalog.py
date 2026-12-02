"""Place catalog port. Owner: places. Consumer: events.

Events uses it for the place pick, the place card, the A19 warning and the A20 re-check
(BRQ-04 S7.4, S7.6, A19, A20). Until the places epic, events binds it to an `INTERIM (epic 14)`
adapter.
"""

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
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
    opens: dt.time
    closes: dt.time


@dataclass(frozen=True)
class PlaceDayHoursValue:
    date: dt.date
    is_closed: bool
    intervals: tuple[TimeIntervalValue, ...]
    access_note: str | None
    checked_at: dt.date | None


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
        self, place_id: UUID, on_date: dt.date, language: str
    ) -> PlaceDayHoursValue: ...

    async def check_availability(
        self, place_id: UUID, start_at: dt.datetime, end_at: dt.datetime
    ) -> PlaceAvailabilityStatus: ...
