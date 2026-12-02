"""places `PlaceCatalogReader` over the places tables (`_ports.md`; BRQ-04 S7.4, S7.6, A19, A20).

Archived places are answered like active ones, so an event keeps its place card (A20). Localized
fields fall back to `ru`. An unknown id is absent from `get_places` and raises `PlaceNotFound`
from `get_day_hours` and `check_availability`. A failing database call raises and the platform
answers 503 `DEPENDENCY_UNAVAILABLE`.
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Literal, cast
from uuid import UUID

from geoalchemy2 import Geometry
from sqlalchemy import cast as sql_cast
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.place_catalog import (
    PlaceAvailabilityStatus,
    PlaceDayHoursValue,
    PlaceNotFound,
    PlaceSummary,
    TimeIntervalValue,
)
from app.modules.places.application.texts.place_kind_labels_text import place_kind_labels_text
from app.modules.places.domain.entities import HoursException
from app.modules.places.domain.enums import PlaceKind
from app.modules.places.domain.rules.availability import nature_availability, venue_availability
from app.modules.places.domain.rules.localized_text import localized_name, localized_text
from app.modules.places.domain.rules.opening_hours import (
    LOCAL_ZONE,
    day_hours,
    parse_exception,
    parse_weekly_hours,
)
from app.modules.places.domain.rules.season import is_in_season, season_window
from app.modules.places.infrastructure.persistence.sqlalchemy_models import (
    PlaceHoursExceptionModel,
    PlaceModel,
    PlacePhotoModel,
)


class PlacesPlaceCatalogReader:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_places(
        self, place_ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, PlaceSummary]:
        if not place_ids:
            return {}
        rows = (
            await self._session.execute(
                select(
                    PlaceModel,
                    func.ST_Y(sql_cast(PlaceModel.point, Geometry())).label("lat"),
                    func.ST_X(sql_cast(PlaceModel.point, Geometry())).label("lng"),
                ).where(PlaceModel.id.in_(set(place_ids)))
            )
        ).all()
        covers = {
            cover.place_id: cover
            for cover in (
                await self._session.execute(
                    select(PlacePhotoModel).where(
                        PlacePhotoModel.place_id.in_({row.PlaceModel.id for row in rows}),
                        PlacePhotoModel.position == 0,
                    )
                )
            ).scalars()
        }
        summaries: dict[UUID, PlaceSummary] = {}
        for row in rows:
            place = row.PlaceModel
            cover = covers.get(place.id)
            summaries[place.id] = PlaceSummary(
                place_id=place.id,
                city_id=place.city_id,
                district_id=place.district_id,
                kind=cast(Literal["nature", "venue"], place.kind),
                kind_label=place_kind_labels_text(place.kind, place.subtype, language),
                name=localized_name(place.name_ru, place.name_kk, place.name_en, language),
                address=place.address,
                lat=float(row.lat),
                lng=float(row.lng),
                cover_media_id=cover.media_id if cover is not None else None,
                cover_alt_text=(
                    localized_text(cover.alt_text, language) if cover is not None else None
                ),
                is_archived=place.state == "archived",
            )
        return summaries

    async def get_day_hours(
        self, place_id: UUID, on_date: date, language: str
    ) -> PlaceDayHoursValue:
        place = await self._get_place(place_id)
        if place.kind == PlaceKind.NATURE:
            window = season_window(place.access_season_start, place.access_season_end)
            return PlaceDayHoursValue(
                date=on_date,
                is_closed=window is not None and not is_in_season(on_date, window),
                intervals=(),
                access_note=localized_text(place.access_season_text, language)
                or localized_text(place.access_entry_text, language),
                checked_at=place.checked_at,
            )
        weekly = parse_weekly_hours(place.opening_hours)
        exceptions = await self._exceptions(place_id, on_date - timedelta(days=1), on_date)
        hours = day_hours(on_date, weekly or {}, exceptions)
        if weekly is None and not hours.is_exception:
            # No hours data: the date is neither open nor closed (Decision G4).
            return PlaceDayHoursValue(on_date, False, (), None, place.checked_at)
        note = hours.note
        return PlaceDayHoursValue(
            date=on_date,
            is_closed=hours.is_closed,
            intervals=tuple(
                TimeIntervalValue(interval.opens, interval.closes) for interval in hours.intervals
            ),
            access_note=localized_text(note, language),
            checked_at=place.checked_at,
        )

    async def check_availability(
        self, place_id: UUID, start_at: datetime, end_at: datetime
    ) -> PlaceAvailabilityStatus:
        if start_at.tzinfo is None or end_at.tzinfo is None:
            raise ValueError("start_at and end_at must be timezone-aware")
        if end_at <= start_at:
            raise ValueError("end_at must be after start_at")
        place = await self._get_place(place_id)
        start = start_at.astimezone(LOCAL_ZONE).replace(tzinfo=None)
        end = end_at.astimezone(LOCAL_ZONE).replace(tzinfo=None)
        if place.kind == PlaceKind.NATURE:
            return nature_availability(
                start, end, season_window(place.access_season_start, place.access_season_end)
            )
        exceptions = await self._exceptions(
            place_id, start.date() - timedelta(days=1), end.date() + timedelta(days=1)
        )
        return venue_availability(start, end, parse_weekly_hours(place.opening_hours), exceptions)

    async def _get_place(self, place_id: UUID) -> PlaceModel:
        place = (
            await self._session.execute(select(PlaceModel).where(PlaceModel.id == place_id))
        ).scalar_one_or_none()
        if place is None:
            raise PlaceNotFound(str(place_id))
        return place

    async def _exceptions(
        self, place_id: UUID, first: date, last: date
    ) -> dict[date, HoursException]:
        rows = (
            await self._session.execute(
                select(PlaceHoursExceptionModel).where(
                    PlaceHoursExceptionModel.place_id == place_id,
                    PlaceHoursExceptionModel.date.between(first, last),
                )
            )
        ).scalars()
        return {
            row.date: parse_exception(row.date, row.is_closed, row.intervals, row.note)
            for row in rows
        }
