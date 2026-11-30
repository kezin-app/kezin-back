from typing import Any
from uuid import UUID

from geoalchemy2 import Geometry
from sqlalchemy import Select, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination.schemas import SortingMethod
from app.common.pagination.sqlalchemy import SortColumns, apply_sorting
from app.modules.catalogs.domain.entities import Category, City, District
from app.modules.catalogs.infrastructure.persistence.sqlalchemy_models import (
    CategoryModel,
    CityModel,
    DistrictModel,
)

_ACTIVE = "active"
_NAME_COLUMNS = {"ru": CityModel.name_ru, "kk": CityModel.name_kk, "en": CityModel.name_en}
_DISTRICT_NAME_COLUMNS = {
    "ru": DistrictModel.name_ru,
    "kk": DistrictModel.name_kk,
    "en": DistrictModel.name_en,
}
_CATEGORY_NAME_COLUMNS = {
    "ru": CategoryModel.name_ru,
    "kk": CategoryModel.name_kk,
    "en": CategoryModel.name_en,
}


class SqlAlchemyCatalogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_active_cities(
        self,
        *,
        language: str,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> list[City]:
        name = _NAME_COLUMNS.get(language, CityModel.name_ru)
        center = cast(CityModel.center, Geometry())
        sort_columns: SortColumns = {"position": CityModel.position, "name": name}
        statement = select(
            CityModel.id,
            CityModel.slug,
            name.label("name"),
            CityModel.is_default,
            func.ST_Y(center).label("lat"),
            func.ST_X(center).label("lng"),
        ).where(CityModel.state == _ACTIVE)
        statement = apply_sorting(
            statement, sort_key=sort_key, sorting_method=sorting_method, sort_columns=sort_columns
        )
        rows = await self._session.execute(
            statement.order_by(CityModel.slug).offset(offset).limit(limit)
        )
        return [
            City(
                id=row.id,
                slug=row.slug,
                name=row.name,
                is_default=row.is_default,
                center_lat=float(row.lat),
                center_lng=float(row.lng),
            )
            for row in rows
        ]

    async def count_active_cities(self) -> int:
        return (
            await self._session.execute(
                select(func.count()).select_from(CityModel).where(CityModel.state == _ACTIVE)
            )
        ).scalar_one()

    async def is_active_city(self, city_id: UUID) -> bool:
        found = await self._session.execute(
            select(CityModel.id).where(CityModel.id == city_id, CityModel.state == _ACTIVE)
        )
        return found.scalar_one_or_none() is not None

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
        name = _DISTRICT_NAME_COLUMNS.get(language, DistrictModel.name_ru)
        center = cast(DistrictModel.center, Geometry())
        sort_columns: SortColumns = {"position": DistrictModel.position, "name": name}
        statement = select(
            DistrictModel.id,
            DistrictModel.city_id,
            DistrictModel.slug,
            name.label("name"),
            func.ST_Y(center).label("lat"),
            func.ST_X(center).label("lng"),
        ).where(DistrictModel.city_id == city_id, DistrictModel.state == _ACTIVE)
        statement = apply_sorting(
            statement, sort_key=sort_key, sorting_method=sorting_method, sort_columns=sort_columns
        )
        rows = await self._session.execute(
            statement.order_by(DistrictModel.slug).offset(offset).limit(limit)
        )
        return [
            District(
                id=row.id,
                city_id=row.city_id,
                slug=row.slug,
                name=row.name,
                center_lat=float(row.lat),
                center_lng=float(row.lng),
            )
            for row in rows
        ]

    async def count_active_districts(self, city_id: UUID) -> int:
        return (
            await self._session.execute(
                select(func.count())
                .select_from(DistrictModel)
                .where(DistrictModel.city_id == city_id, DistrictModel.state == _ACTIVE)
            )
        ).scalar_one()

    async def list_active_categories(
        self,
        *,
        language: str,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int | None,
    ) -> list[Category]:
        name = _CATEGORY_NAME_COLUMNS.get(language, CategoryModel.name_ru)
        sort_columns: SortColumns = {"position": CategoryModel.position, "name": name}
        columns: tuple[Any, ...] = (
            CategoryModel.id,
            CategoryModel.slug,
            name.label("name"),
            CategoryModel.position,
        )
        statement: Select[Any] = select(*columns).where(CategoryModel.state == _ACTIVE)
        statement = apply_sorting(
            statement, sort_key=sort_key, sorting_method=sorting_method, sort_columns=sort_columns
        )
        ties = (
            (name, CategoryModel.slug)
            if sort_key == "position"
            else (CategoryModel.position, CategoryModel.slug)
        )
        statement = statement.order_by(*ties).offset(offset)
        if limit is not None:
            statement = statement.limit(limit)
        return [
            Category(id=row.id, slug=row.slug, name=row.name, position=row.position)
            for row in await self._session.execute(statement)
        ]

    async def count_active_categories(self) -> int:
        return (
            await self._session.execute(
                select(func.count())
                .select_from(CategoryModel)
                .where(CategoryModel.state == _ACTIVE)
            )
        ).scalar_one()

    async def get_default_city_id(self) -> UUID:
        city_id = (
            await self._session.execute(select(CityModel.id).where(CityModel.is_default.is_(True)))
        ).scalar_one_or_none()
        if city_id is None:
            raise LookupError("no default catalog city")
        return city_id
