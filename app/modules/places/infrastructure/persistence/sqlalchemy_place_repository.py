from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any
from uuid import UUID

from geoalchemy2 import Geometry
from sqlalchemy import Select, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.places.domain.entities import HoursException, PlacePhoto, PlaceRecord
from app.modules.places.domain.rules.opening_hours import parse_exception
from app.modules.places.infrastructure.persistence.sqlalchemy_models import (
    PlaceCategoryModel,
    PlaceHoursExceptionModel,
    PlaceModel,
    PlacePhotoModel,
)


def select_places() -> Select[Any]:
    """`places` rows with the map point split into latitude and longitude."""
    point = cast(PlaceModel.point, Geometry())
    return select(PlaceModel, func.ST_Y(point).label("lat"), func.ST_X(point).label("lng"))


def to_record(model: PlaceModel, lat: float, lng: float) -> PlaceRecord:
    return PlaceRecord(
        id=model.id,
        city_id=model.city_id,
        district_id=model.district_id,
        kind=model.kind,
        subtype=model.subtype,
        name_ru=model.name_ru,
        name_kk=model.name_kk,
        name_en=model.name_en,
        short_description=model.short_description,
        description=model.description,
        address=model.address,
        lat=float(lat),
        lng=float(lng),
        opening_hours=model.opening_hours,
        access_season_text=model.access_season_text,
        access_season_start=model.access_season_start,
        access_season_end=model.access_season_end,
        access_entry_text=model.access_entry_text,
        access_pass_required=model.access_pass_required,
        how_to_get=model.how_to_get,
        tips=model.tips,
        checked_at=model.checked_at,
        state=model.state,
        updated_at=model.updated_at,
    )


class SqlAlchemyPlaceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_places(self, place_ids: Sequence[UUID]) -> Mapping[UUID, PlaceRecord]:
        if not place_ids:
            return {}
        rows = await self._session.execute(select_places().where(PlaceModel.id.in_(set(place_ids))))
        return {row.PlaceModel.id: to_record(row.PlaceModel, row.lat, row.lng) for row in rows}

    async def get_covers(self, place_ids: Sequence[UUID]) -> Mapping[UUID, PlacePhoto]:
        if not place_ids:
            return {}
        rows = await self._session.execute(
            select(PlacePhotoModel).where(
                PlacePhotoModel.place_id.in_(set(place_ids)), PlacePhotoModel.position == 0
            )
        )
        return {
            photo.place_id: PlacePhoto(photo.media_id, photo.alt_text, photo.position)
            for photo in rows.scalars()
        }

    async def get_exceptions(
        self, place_ids: Sequence[UUID], first: date, last: date
    ) -> Mapping[UUID, Mapping[date, HoursException]]:
        if not place_ids:
            return {}
        rows = await self._session.execute(
            select(PlaceHoursExceptionModel).where(
                PlaceHoursExceptionModel.place_id.in_(set(place_ids)),
                PlaceHoursExceptionModel.date.between(first, last),
            )
        )
        grouped: dict[UUID, dict[date, HoursException]] = defaultdict(dict)
        for row in rows.scalars():
            grouped[row.place_id][row.date] = parse_exception(
                row.date, row.is_closed, row.intervals, row.note
            )
        return grouped

    async def list_photos(self, place_id: UUID) -> list[PlacePhoto]:
        rows = await self._session.execute(
            select(PlacePhotoModel)
            .where(PlacePhotoModel.place_id == place_id)
            .order_by(PlacePhotoModel.position)
        )
        return [
            PlacePhoto(photo.media_id, photo.alt_text, photo.position) for photo in rows.scalars()
        ]

    async def list_all_exceptions(self, place_id: UUID) -> list[HoursException]:
        rows = await self._session.execute(
            select(PlaceHoursExceptionModel)
            .where(PlaceHoursExceptionModel.place_id == place_id)
            .order_by(PlaceHoursExceptionModel.date)
        )
        return [
            parse_exception(row.date, row.is_closed, row.intervals, row.note)
            for row in rows.scalars()
        ]

    async def list_category_ids(self, place_id: UUID) -> list[UUID]:
        rows = await self._session.execute(
            select(PlaceCategoryModel.category_id)
            .where(PlaceCategoryModel.place_id == place_id)
            .order_by(PlaceCategoryModel.category_id)
        )
        return list(rows.scalars())
