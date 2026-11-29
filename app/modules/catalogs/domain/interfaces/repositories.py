from typing import Protocol

from app.common.pagination.schemas import SortingMethod
from app.modules.catalogs.domain.entities import City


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
