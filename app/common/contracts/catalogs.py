"""Catalog port. Owner: catalogs. Consumers: events, places, users, geo, analytics.

Until the catalogs epic, users binds it to an interim adapter over the catalog seed files.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class CatalogItemValue:
    id: UUID
    name: str  # localized
    slug: str
    is_active: bool


class CatalogReader(Protocol):
    async def get_categories(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]: ...

    async def get_cities(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]: ...

    async def get_districts(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]: ...

    async def get_default_city_id(self) -> UUID: ...

    async def get_city_bbox(
        self, city_id: UUID
    ) -> tuple[float, float, float, float] | None: ...  # min_lng, min_lat, max_lng, max_lat

    async def get_district_center(
        self, district_id: UUID
    ) -> tuple[float, float] | None: ...  # lat, lng

    async def resolve_district(
        self, city_id: UUID, lat: float, lng: float
    ) -> UUID | None: ...  # Decision Q-DISTRICT (DECISIONS.md)
