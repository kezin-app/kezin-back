from collections.abc import Mapping, Sequence
from datetime import date
from typing import Protocol
from uuid import UUID

from app.modules.places.domain.entities import (
    HoursException,
    PlaceFilters,
    PlacePhoto,
    PlaceRecord,
)


class PlaceRepository(Protocol):
    """Places and their children on one SQLAlchemy session; reads never commit."""

    async def get_places(self, place_ids: Sequence[UUID]) -> Mapping[UUID, PlaceRecord]:
        """Places of any state by id; unknown ids are absent."""
        ...

    async def get_covers(self, place_ids: Sequence[UUID]) -> Mapping[UUID, PlacePhoto]:
        """The position-0 photo of each place that has one."""
        ...

    async def get_exceptions(
        self, place_ids: Sequence[UUID], first: date, last: date
    ) -> Mapping[UUID, Mapping[date, HoursException]]:
        """Hours exceptions dated `first` to `last`, inclusive, grouped by place."""
        ...


class PlaceListRepository(Protocol):
    """List queries over active places; reads never commit."""

    async def list_ids_by_name(
        self, filters: PlaceFilters, *, descending: bool, offset: int, limit: int | None
    ) -> list[UUID]:
        """Matching ids ordered by the localized name (ru when empty), ties by id."""
        ...

    async def list_ids_by_distance(
        self,
        filters: PlaceFilters,
        *,
        near_lat: float,
        near_lng: float,
        descending: bool,
        offset: int,
        limit: int,
    ) -> list[UUID]:
        """Matching ids ordered by the distance from the point, ties by name then id. The point
        is a bound query value only."""
        ...

    async def count(self, filters: PlaceFilters) -> int: ...
