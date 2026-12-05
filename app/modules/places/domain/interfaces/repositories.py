from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import SortingMethod
from app.modules.places.domain.entities import (
    AdminPlaceFilter,
    AdminPlaceListRow,
    HoursException,
    PlaceDraft,
    PlaceFilters,
    PlacePhoto,
    PlaceRecord,
    PlaceStamps,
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

    async def list_photos(self, place_id: UUID) -> list[PlacePhoto]:
        """Every photo of the place in cover order."""
        ...

    async def list_all_exceptions(self, place_id: UUID) -> list[HoursException]:
        """Every dated hours exception of the place, oldest first."""
        ...

    async def list_category_ids(self, place_id: UUID) -> list[UUID]: ...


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


class AdminPlaceRepository(Protocol):
    """Staff reads of places on one SQLAlchemy session; reads never commit."""

    async def list_page(
        self,
        filters: AdminPlaceFilter,
        *,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[list[AdminPlaceListRow], int]:
        """One page of places of any state and the total count. Raises `InvalidSortKeyError`
        for a sort key other than `name`, `checked_at` or `updated_at`."""
        ...

    async def get_stamps(self, place_id: UUID) -> PlaceStamps | None: ...

    async def insert_place(
        self,
        place_id: UUID,
        draft: PlaceDraft,
        *,
        checked_at: date,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        """Insert the place and its exceptions, photos and categories. The caller commits."""
        ...

    async def lock_place(self, place_id: UUID) -> PlaceRecord | None:
        """The place row locked `FOR UPDATE` until the transaction ends; None when unknown."""
        ...

    async def update_place(
        self,
        place_id: UUID,
        draft: PlaceDraft,
        *,
        checked_at: date | None,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        """Replace the curated columns and the exceptions, photos and categories (deleted and
        inserted again: UNIQUE(place_id, position) holds at statement end). The caller locked
        the row and commits."""
        ...

    async def set_state(
        self,
        place_id: UUID,
        *,
        state: str,
        archived_at: datetime | None,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        """Change only `state`, `archived_at`, `updated_by` and `updated_at` of a locked row."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
