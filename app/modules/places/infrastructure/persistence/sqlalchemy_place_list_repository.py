from uuid import UUID

from sqlalchemy import ColumnElement, Select, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.places.domain.entities import PlaceFilters
from app.modules.places.infrastructure.persistence.sqlalchemy_models import (
    PlaceCategoryModel,
    PlaceModel,
)

_NAME_COLUMNS = {"ru": PlaceModel.name_ru, "kk": PlaceModel.name_kk, "en": PlaceModel.name_en}
_LIKE_ESCAPE = "\\"


def _localized_name(language: str) -> ColumnElement[str]:
    column = _NAME_COLUMNS.get(language, PlaceModel.name_ru)
    return func.coalesce(func.nullif(column, ""), PlaceModel.name_ru)


def _escape_like(value: str) -> str:
    return (
        value.replace(_LIKE_ESCAPE, _LIKE_ESCAPE * 2)
        .replace("%", _LIKE_ESCAPE + "%")
        .replace("_", _LIKE_ESCAPE + "_")
    )


def _matching(statement: Select, filters: PlaceFilters) -> Select:
    statement = statement.where(PlaceModel.city_id == filters.city_id, PlaceModel.state == "active")
    if filters.kind is not None:
        statement = statement.where(PlaceModel.kind == filters.kind)
    if filters.category_id is not None:
        statement = statement.where(
            exists().where(
                PlaceCategoryModel.place_id == PlaceModel.id,
                PlaceCategoryModel.category_id == filters.category_id,
            )
        )
    if filters.query is not None:
        statement = statement.where(
            PlaceModel.search_text.ilike(
                f"%{_escape_like(filters.query.lower())}%", escape=_LIKE_ESCAPE
            )
        )
    return statement


class SqlAlchemyPlaceListRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_ids_by_name(
        self, filters: PlaceFilters, *, descending: bool, offset: int, limit: int | None
    ) -> list[UUID]:
        name = func.lower(_localized_name(filters.language))
        order = (name.desc(), PlaceModel.id.desc()) if descending else (name, PlaceModel.id)
        statement = _matching(select(PlaceModel.id), filters).order_by(*order).offset(offset)
        if limit is not None:
            statement = statement.limit(limit)
        return list((await self._session.execute(statement)).scalars())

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
        near = func.ST_GeogFromText(f"SRID=4326;POINT({near_lng!r} {near_lat!r})")
        distance = func.ST_Distance(PlaceModel.point, near)
        name = func.lower(_localized_name(filters.language))
        order = (
            (distance.desc(), name.desc(), PlaceModel.id.desc())
            if descending
            else (distance, name, PlaceModel.id)
        )
        statement = (
            _matching(select(PlaceModel.id), filters).order_by(*order).offset(offset).limit(limit)
        )
        return list((await self._session.execute(statement)).scalars())

    async def count(self, filters: PlaceFilters) -> int:
        statement = _matching(select(func.count()).select_from(PlaceModel), filters)
        return int((await self._session.execute(statement)).scalar_one())
