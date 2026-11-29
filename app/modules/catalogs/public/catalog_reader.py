"""catalogs `CatalogReader` over the catalog tables (`_ports.md`; Decision Q-DISTRICT).

Archived rows resolve by id with `is_active = false`; unknown ids are absent from the mapping.
Names are `name_<language>` for ru, kk and en, else `name_ru`. A failing database call raises
and the platform answers 503 `DEPENDENCY_UNAVAILABLE`; the reader never returns made-up values.
"""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from geoalchemy2 import Geometry
from sqlalchemy import cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.catalogs import CatalogItemValue
from app.modules.catalogs.infrastructure.persistence.sqlalchemy_models import (
    CategoryModel,
    CityModel,
    DistrictModel,
)

_FALLBACK_LANGUAGE = "ru"
_ACTIVE = "active"
_NAME_COLUMNS = {"ru": "name_ru", "kk": "name_kk", "en": "name_en"}


class CatalogsCatalogReader:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_categories(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return await self._items(CategoryModel, ids, language)

    async def get_cities(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return await self._items(CityModel, ids, language)

    async def get_districts(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return await self._items(DistrictModel, ids, language)

    async def get_default_city_id(self) -> UUID:
        """Raises `LookupError` when no city is the default: the seed guarantees one."""
        city_id = (
            await self._session.execute(select(CityModel.id).where(CityModel.is_default.is_(True)))
        ).scalar_one_or_none()
        if city_id is None:
            raise LookupError("no default catalog city")
        return city_id

    async def get_city_bbox(self, city_id: UUID) -> tuple[float, float, float, float] | None:
        geometry = cast(CityModel.bbox, Geometry())
        row = (
            await self._session.execute(
                select(
                    func.ST_XMin(geometry).label("min_lng"),
                    func.ST_YMin(geometry).label("min_lat"),
                    func.ST_XMax(geometry).label("max_lng"),
                    func.ST_YMax(geometry).label("max_lat"),
                ).where(CityModel.id == city_id)
            )
        ).one_or_none()
        if row is None:
            return None
        return float(row.min_lng), float(row.min_lat), float(row.max_lng), float(row.max_lat)

    async def get_district_center(self, district_id: UUID) -> tuple[float, float] | None:
        geometry = cast(DistrictModel.center, Geometry())
        row = (
            await self._session.execute(
                select(func.ST_Y(geometry).label("lat"), func.ST_X(geometry).label("lng")).where(
                    DistrictModel.id == district_id
                )
            )
        ).one_or_none()
        if row is None:
            return None
        return float(row.lat), float(row.lng)

    async def resolve_district(self, city_id: UUID, lat: float, lng: float) -> UUID | None:
        """The active district of the city that covers the point; a border point goes to the
        lowest position, then slug. Raises `ValueError` for coordinates out of range."""
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            raise ValueError("latitude or longitude out of range")
        point = func.ST_GeogFromText(f"SRID=4326;POINT({lng!r} {lat!r})")
        return (
            await self._session.execute(
                select(DistrictModel.id)
                .where(
                    DistrictModel.city_id == city_id,
                    DistrictModel.state == _ACTIVE,
                    func.ST_Covers(DistrictModel.boundary, point),
                )
                .order_by(DistrictModel.position, DistrictModel.slug)
                .limit(1)
            )
        ).scalar_one_or_none()

    async def _items(
        self, model: Any, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        if not ids:
            return {}
        name = getattr(model, _NAME_COLUMNS.get(language, _NAME_COLUMNS[_FALLBACK_LANGUAGE]))
        rows = await self._session.execute(
            select(model.id, model.slug, name.label("name"), model.state).where(
                model.id.in_(set(ids))
            )
        )
        return {
            row.id: CatalogItemValue(
                id=row.id, name=row.name, slug=row.slug, is_active=row.state == _ACTIVE
            )
            for row in rows
        }
