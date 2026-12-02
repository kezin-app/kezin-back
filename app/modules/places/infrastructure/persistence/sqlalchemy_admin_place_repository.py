from uuid import UUID

from sqlalchemy import ColumnElement, Select, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.places.domain.entities import AdminPlaceFilter, AdminPlaceListRow, PlaceStamps
from app.modules.places.infrastructure.persistence.sqlalchemy_models import (
    PlaceCategoryModel,
    PlaceModel,
)

_LIKE_ESCAPE = "\\"
_NAME_COLUMNS = {"ru": PlaceModel.name_ru, "kk": PlaceModel.name_kk, "en": PlaceModel.name_en}


def _escape_like(value: str) -> str:
    return (
        value.replace(_LIKE_ESCAPE, _LIKE_ESCAPE * 2)
        .replace("%", _LIKE_ESCAPE + "%")
        .replace("_", _LIKE_ESCAPE + "_")
    )


def _localized_name(language: str) -> ColumnElement[str]:
    column = _NAME_COLUMNS.get(language, PlaceModel.name_ru)
    return func.coalesce(func.nullif(column, ""), PlaceModel.name_ru)


def _matching(statement: Select, filters: AdminPlaceFilter) -> Select:
    if filters.city_id is not None:
        statement = statement.where(PlaceModel.city_id == filters.city_id)
    if filters.district_id is not None:
        statement = statement.where(PlaceModel.district_id == filters.district_id)
    if filters.kind is not None:
        statement = statement.where(PlaceModel.kind == filters.kind)
    if filters.state is not None:
        statement = statement.where(PlaceModel.state == filters.state)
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
    if filters.not_checked is not None:
        stale = or_(PlaceModel.checked_at.is_(None), PlaceModel.checked_at < filters.stale_before)
        statement = statement.where(stale if filters.not_checked else ~stale)
    return statement


class SqlAlchemyAdminPlaceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_page(
        self,
        filters: AdminPlaceFilter,
        *,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[list[AdminPlaceListRow], int]:
        total = await self._session.scalar(
            _matching(select(func.count()).select_from(PlaceModel), filters)
        )
        statement = _matching(
            select(
                PlaceModel.id,
                PlaceModel.name_ru,
                PlaceModel.name_kk,
                PlaceModel.name_en,
                PlaceModel.kind,
                PlaceModel.subtype,
                PlaceModel.district_id,
                PlaceModel.state,
                PlaceModel.checked_at,
                PlaceModel.updated_at,
            ),
            filters,
        )
        params = PaginationParams(
            page_number=1, limit=limit, sorting_method=sorting_method, sort_key=sort_key
        )
        statement = sort_admin_query(
            statement,
            params,
            {
                "name": _localized_name(filters.language),
                "checked_at": PlaceModel.checked_at,
                "updated_at": PlaceModel.updated_at,
            },
            tie_breakers=(PlaceModel.id,),
        )
        rows = await self._session.execute(statement.offset(offset).limit(limit))
        return [
            AdminPlaceListRow(
                id=row.id,
                name_ru=row.name_ru,
                name_kk=row.name_kk,
                name_en=row.name_en,
                kind=row.kind,
                subtype=row.subtype,
                district_id=row.district_id,
                state=row.state,
                checked_at=row.checked_at,
                updated_at=row.updated_at,
            )
            for row in rows
        ], int(total or 0)

    async def get_stamps(self, place_id: UUID) -> PlaceStamps | None:
        row = (
            await self._session.execute(
                select(
                    PlaceModel.archived_at,
                    PlaceModel.created_by,
                    PlaceModel.updated_by,
                    PlaceModel.created_at,
                    PlaceModel.updated_at,
                ).where(PlaceModel.id == place_id)
            )
        ).first()
        if row is None:
            return None
        return PlaceStamps(
            row.archived_at, row.created_by, row.updated_by, row.created_at, row.updated_at
        )
