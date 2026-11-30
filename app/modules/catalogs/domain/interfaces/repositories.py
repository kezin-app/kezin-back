from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import SortingMethod
from app.modules.catalogs.domain.entities import Category, City, District


class CatalogRepository(Protocol):
    """Catalog tables on one SQLAlchemy session; read-only, never commits."""

    async def list_active_cities(
        self,
        *,
        language: str,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> list[City]:
        """Active cities named in `language` (ru when it has no column), sorted by `position`
        or by the localized `name`; ties by slug so pages are stable."""
        ...

    async def count_active_cities(self) -> int: ...

    async def is_active_city(self, city_id: UUID) -> bool: ...

    async def list_active_districts(
        self,
        *,
        city_id: UUID,
        language: str,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> list[District]:
        """Active districts of the city named in `language` (ru when it has no column), sorted
        by the localized `name` or by `position`; ties by slug so pages are stable."""
        ...

    async def count_active_districts(self, city_id: UUID) -> int: ...

    async def list_active_categories(
        self,
        *,
        language: str,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int | None,
    ) -> list[Category]:
        """Active categories named in `language` (ru when it has no column), sorted by
        `position` (ties by name, then slug) or by the localized `name` (ties by position, then
        slug); `limit=None` returns them all."""
        ...

    async def count_active_categories(self) -> int: ...

    async def get_default_city_id(self) -> UUID:
        """The default city, whatever its state; `LookupError` when none exists."""
        ...
