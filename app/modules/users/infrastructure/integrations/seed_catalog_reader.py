"""INTERIM (epic 3): stands in for catalogs `CatalogReader` until the catalogs epic.

Reads `city.json` and `categories.json` of the catalog seed directory. Ids are uuid5 of the URL
namespace and `kezin:catalogs:<kind>:<slug>`; the catalogs epic gives its rows the same ids.
"""

import asyncio
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from app.common.contracts.catalogs import CatalogItemValue

_FALLBACK_LANGUAGE = "ru"
_NOT_IN_INTERIM = "CatalogReader.{method} arrives with the catalogs epic"


@dataclass(frozen=True)
class _SeedItem:
    id: UUID
    slug: str
    names: Mapping[str, str]

    def localized(self, language: str) -> CatalogItemValue:
        name = self.names.get(language) or self.names[_FALLBACK_LANGUAGE]
        return CatalogItemValue(id=self.id, name=name, slug=self.slug, is_active=True)


@dataclass(frozen=True)
class _SeedCatalog:
    cities: Mapping[UUID, _SeedItem]
    categories: Mapping[UUID, _SeedItem]
    default_city_id: UUID
    default_city_bbox: tuple[float, float, float, float] | None


def _seed_id(kind: str, slug: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"kezin:catalogs:{kind}:{slug}")


def _seed_item(kind: str, entry: Mapping[str, Any]) -> _SeedItem:
    slug = str(entry["slug"])
    return _SeedItem(id=_seed_id(kind, slug), slug=slug, names=dict(entry["names"]))


def _bbox(entry: Mapping[str, Any]) -> tuple[float, float, float, float] | None:
    values = entry.get("bbox")
    if not isinstance(values, list) or len(values) != 4:
        return None
    min_lng, min_lat, max_lng, max_lat = (float(value) for value in values)
    return min_lng, min_lat, max_lng, max_lat


def _load_catalog(directory: Path) -> _SeedCatalog:
    city_entry = json.loads((directory / "city.json").read_text(encoding="utf-8"))
    city = _seed_item("city", city_entry)
    category_entries = json.loads((directory / "categories.json").read_text(encoding="utf-8"))
    categories = [_seed_item("category", entry) for entry in category_entries]
    return _SeedCatalog(
        cities={city.id: city},
        categories={category.id: category for category in categories},
        default_city_id=city.id,
        default_city_bbox=_bbox(city_entry),
    )


class SeedCatalogReader:
    """INTERIM (epic 3): stands in for catalogs `CatalogReader` until the catalogs epic.

    The seed files are read once, on the first call, off the event loop. Names fall back to ru.
    """

    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self._catalog: _SeedCatalog | None = None
        self._lock = asyncio.Lock()

    async def get_categories(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        catalog = await self._load()
        return _localized(catalog.categories, ids, language)

    async def get_cities(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        catalog = await self._load()
        return _localized(catalog.cities, ids, language)

    async def get_districts(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="get_districts"))

    async def get_default_city_id(self) -> UUID:
        return (await self._load()).default_city_id

    async def get_city_bbox(self, city_id: UUID) -> tuple[float, float, float, float] | None:
        # INTERIM (epic 7): geo needs the bbox of the one seeded city (`bbox` of city.json,
        # min_lng, min_lat, max_lng, max_lat); catalogs rebinds the port and deletes this.
        catalog = await self._load()
        return catalog.default_city_bbox if city_id == catalog.default_city_id else None

    async def get_district_center(self, district_id: UUID) -> tuple[float, float] | None:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="get_district_center"))

    async def resolve_district(self, city_id: UUID, lat: float, lng: float) -> UUID | None:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="resolve_district"))

    async def _load(self) -> _SeedCatalog:
        if self._catalog is not None:
            return self._catalog
        async with self._lock:
            if self._catalog is None:
                self._catalog = await asyncio.to_thread(_load_catalog, self._directory)
            return self._catalog


def _localized(
    items: Mapping[UUID, _SeedItem], ids: Sequence[UUID], language: str
) -> Mapping[UUID, CatalogItemValue]:
    return {item_id: items[item_id].localized(language) for item_id in ids if item_id in items}
