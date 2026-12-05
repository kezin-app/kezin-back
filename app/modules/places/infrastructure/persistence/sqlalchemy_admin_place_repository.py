from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from geoalchemy2 import WKTElement
from sqlalchemy import ColumnElement, Select, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.places.domain.entities import (
    AdminPlaceFilter,
    AdminPlaceListRow,
    PlaceDraft,
    PlaceRecord,
    PlaceStamps,
)
from app.modules.places.infrastructure.persistence.sqlalchemy_models import (
    PlaceCategoryModel,
    PlaceHoursExceptionModel,
    PlaceModel,
    PlacePhotoModel,
)
from app.modules.places.infrastructure.persistence.sqlalchemy_place_repository import (
    select_places,
    to_record,
)


def _json(value: Any) -> Any:
    """A mapping as a plain dict for a JSONB column; None stays None."""
    return dict(value) if value is not None else None


def format_stored(value: time) -> str:
    return f"{value.hour:02d}:{value.minute:02d}"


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

    async def insert_place(
        self,
        place_id: UUID,
        draft: PlaceDraft,
        *,
        checked_at: date,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        self._session.add(
            PlaceModel(
                id=place_id,
                city_id=draft.city_id,
                district_id=draft.district_id,
                kind=draft.kind,
                subtype=draft.subtype,
                name_ru=draft.name_ru,
                name_kk=draft.name_kk,
                name_en=draft.name_en,
                short_description=draft.short_description,
                description=draft.description,
                address=draft.address,
                point=WKTElement(f"POINT({draft.lng} {draft.lat})", srid=4326),
                opening_hours=draft.opening_hours,
                access_season_text=draft.access_season_text,
                access_season_start=draft.access_season_start,
                access_season_end=draft.access_season_end,
                access_entry_text=draft.access_entry_text,
                access_pass_required=draft.access_pass_required,
                how_to_get=draft.how_to_get,
                tips=draft.tips,
                checked_at=checked_at,
                state="active",
                created_by=staff_id,
                updated_by=staff_id,
                created_at=now,
                updated_at=now,
            )
        )
        await self._session.flush()
        self._add_children(place_id, draft)
        await self._session.flush()

    async def lock_place(self, place_id: UUID) -> PlaceRecord | None:
        row = (
            await self._session.execute(
                select_places()
                .where(PlaceModel.id == place_id)
                .with_for_update(of=PlaceModel)
                .execution_options(populate_existing=True)
            )
        ).first()
        return to_record(row.PlaceModel, row.lat, row.lng) if row else None

    async def update_place(
        self,
        place_id: UUID,
        draft: PlaceDraft,
        *,
        checked_at: date | None,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        model = await self._session.get(PlaceModel, place_id)
        assert model is not None  # locked by the caller
        model.city_id = draft.city_id
        model.district_id = draft.district_id
        model.kind = draft.kind
        model.subtype = draft.subtype
        model.name_ru = draft.name_ru
        model.name_kk = draft.name_kk
        model.name_en = draft.name_en
        model.short_description = _json(draft.short_description)
        model.description = _json(draft.description)
        model.address = draft.address
        model.point = WKTElement(f"POINT({draft.lng} {draft.lat})", srid=4326)
        model.opening_hours = _json(draft.opening_hours)
        model.access_season_text = _json(draft.access_season_text)
        model.access_season_start = draft.access_season_start
        model.access_season_end = draft.access_season_end
        model.access_entry_text = _json(draft.access_entry_text)
        model.access_pass_required = draft.access_pass_required
        model.how_to_get = _json(draft.how_to_get)
        model.tips = _json(draft.tips)
        model.checked_at = checked_at
        model.updated_by = staff_id
        model.updated_at = now
        for child in (PlaceHoursExceptionModel, PlacePhotoModel, PlaceCategoryModel):
            await self._session.execute(delete(child).where(child.place_id == place_id))
        await self._session.flush()
        self._add_children(place_id, draft)
        await self._session.flush()

    async def set_state(
        self,
        place_id: UUID,
        *,
        state: str,
        archived_at: datetime | None,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        model = await self._session.get(PlaceModel, place_id)
        assert model is not None  # locked by the caller
        model.state = state
        model.archived_at = archived_at
        model.updated_by = staff_id
        model.updated_at = now
        await self._session.flush()

    def _add_children(self, place_id: UUID, draft: PlaceDraft) -> None:
        for exception in draft.hours_exceptions:
            self._session.add(
                PlaceHoursExceptionModel(
                    place_id=place_id,
                    date=exception.on_date,
                    is_closed=exception.is_closed,
                    intervals=[
                        {"opens": format_stored(item.opens), "closes": format_stored(item.closes)}
                        for item in exception.intervals
                    ],
                    note=exception.note,
                )
            )
        for photo in draft.photos:
            self._session.add(
                PlacePhotoModel(
                    place_id=place_id,
                    media_id=photo.media_id,
                    alt_text=photo.alt_text,
                    position=photo.position,
                )
            )
        for category_id in draft.category_ids:
            self._session.add(PlaceCategoryModel(place_id=place_id, category_id=category_id))
