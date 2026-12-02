"""Test factory for the places module: seeds a place of either kind in either state.

Rows satisfy every CHECK of `places.md` §2. City, district, category and media ids are plain UUIDs:
the places tables hold no foreign key to them.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from geoalchemy2 import WKTElement
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.places.infrastructure.persistence.sqlalchemy_models import (
    PlaceCategoryModel,
    PlaceHoursExceptionModel,
    PlaceModel,
    PlacePhotoModel,
)

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CITY_ID = UUID("2a28dc09-fb56-53ec-ad97-5bca5d84256a")  # the seeded Almaty
ALMATY_POINT = "POINT(76.9286 43.2567)"
VENUE_HOURS: dict[str, Any] = {
    day: [{"opens": "10:00", "closes": "22:00"}]
    for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
}


def localized(text: str) -> dict[str, str]:
    return {"ru": text, "kk": text, "en": text}


def place_values(*, kind: str = "venue", state: str = "active", **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "id": uuid4(),
        "city_id": CITY_ID,
        "kind": kind,
        "subtype": "cafe" if kind == "venue" else "park",
        "name_ru": "Место",
        "name_kk": "Орын",
        "name_en": "Place",
        "address": "Almaty, Abay 1",
        "point": WKTElement(ALMATY_POINT, srid=4326),
        "state": state,
        "checked_at": date(2026, 11, 20),
        "created_at": NOW,
        "updated_at": NOW,
    }
    if kind == "venue":
        values["opening_hours"] = VENUE_HOURS
    else:
        values.update(
            access_season_text=localized("May to October"),
            access_season_start="05-01",
            access_season_end="10-31",
            access_entry_text=localized("Free entry"),
        )
    if state == "archived":
        values["archived_at"] = NOW
    values.update(overrides)
    return values


def make_place(**kwargs: Any) -> PlaceModel:
    return PlaceModel(**place_values(**kwargs))


def make_exception(place_id: UUID, on_date: date, **overrides: Any) -> PlaceHoursExceptionModel:
    values: dict[str, Any] = {
        "place_id": place_id,
        "date": on_date,
        "is_closed": True,
        "intervals": [],
    }
    values.update(overrides)
    return PlaceHoursExceptionModel(**values)


def make_photo(place_id: UUID, position: int = 0, **overrides: Any) -> PlacePhotoModel:
    values: dict[str, Any] = {
        "place_id": place_id,
        "media_id": uuid4(),
        "alt_text": localized("Photo"),
        "position": position,
    }
    values.update(overrides)
    return PlacePhotoModel(**values)


async def seed_place(
    session: AsyncSession,
    *,
    categories: Sequence[UUID] = (),
    photos: Sequence[PlacePhotoModel] = (),
    exceptions: Sequence[PlaceHoursExceptionModel] = (),
    **kwargs: Any,
) -> PlaceModel:
    place = make_place(**kwargs)
    session.add(place)
    await session.flush()
    for photo in photos:
        photo.place_id = place.id
        session.add(photo)
    for exception in exceptions:
        exception.place_id = place.id
        session.add(exception)
    for category_id in categories:
        session.add(PlaceCategoryModel(place_id=place.id, category_id=category_id))
    await session.flush()
    return place
