"""INTERIM (epic 14): stands in for places `PlaceCatalogReader` until the places epic.

No place exists yet: a lookup finds nothing, no day has hours and availability is unknown.
"""

import datetime as dt
from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.contracts.place_catalog import (
    PlaceAvailabilityStatus,
    PlaceDayHoursValue,
    PlaceSummary,
)


class NoPlacesCatalogReader:
    """INTERIM (epic 14): stands in for places `PlaceCatalogReader` until the places epic."""

    async def get_places(
        self, place_ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, PlaceSummary]:
        return {}

    async def get_day_hours(
        self, place_id: UUID, on_date: dt.date, language: str
    ) -> PlaceDayHoursValue:
        return PlaceDayHoursValue(
            date=on_date, is_closed=False, intervals=(), access_note=None, checked_at=None
        )

    async def check_availability(
        self, place_id: UUID, start_at: dt.datetime, end_at: dt.datetime
    ) -> PlaceAvailabilityStatus:
        return PlaceAvailabilityStatus.UNKNOWN
