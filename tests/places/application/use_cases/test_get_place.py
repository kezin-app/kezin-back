import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.media import MediaImageValue
from app.common.localization.service import reset_locale, set_locale
from app.modules.places.application.dto import GetPlaceQuery
from app.modules.places.application.use_cases.get_place import GetPlaceUseCase
from app.modules.places.domain.entities import HoursException, PlacePhoto, PlaceRecord
from app.modules.places.domain.exceptions import PlaceNotFoundError, PlaceQueryInvalidError

CITY = uuid4()
PLACE = uuid4()
COVER, SECOND, HIDDEN = uuid4(), uuid4(), uuid4()


def _record(**overrides: Any) -> PlaceRecord:
    values: dict[str, Any] = {
        "id": PLACE,
        "city_id": CITY,
        "district_id": None,
        "kind": "venue",
        "subtype": "cafe",
        "name_ru": "Кофейня",
        "name_kk": "",
        "name_en": "Coffee",
        "short_description": None,
        "description": {"ru": "Описание", "kk": "", "en": "About"},
        "address": "Abay 1",
        "lat": 43.25,
        "lng": 76.92,
        "opening_hours": {"monday": [{"opens": "10:00", "closes": "22:00"}]},
        "access_season_text": None,
        "access_season_start": None,
        "access_season_end": None,
        "access_entry_text": None,
        "access_pass_required": False,
        "how_to_get": {"ru": "Автобус", "kk": "", "en": "Bus"},
        "tips": {"ru": "Совет", "kk": "", "en": "Tip"},
        "checked_at": date(2026, 11, 1),
        "state": "archived",
        "updated_at": datetime(2026, 11, 1, tzinfo=UTC),
    }
    values.update(overrides)
    return PlaceRecord(**values)


class _Places:
    def __init__(self, record: PlaceRecord | None) -> None:
        self.record = record

    async def get_places(self, place_ids: Sequence[UUID]) -> Mapping[UUID, PlaceRecord]:
        return {self.record.id: self.record} if self.record else {}

    async def list_photos(self, place_id: UUID) -> list[PlacePhoto]:
        alt = {"ru": "Фото", "kk": "", "en": "Photo"}
        return [PlacePhoto(SECOND, alt, 1), PlacePhoto(COVER, alt, 0), PlacePhoto(HIDDEN, alt, 2)]

    async def list_all_exceptions(self, place_id: UUID) -> list[HoursException]:
        return []

    async def list_category_ids(self, place_id: UUID) -> list[UUID]:
        return []


class _Catalogs:
    async def get_cities(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {CITY: CatalogItemValue(CITY, "Almaty", "almaty", True)}

    async def get_districts(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {}

    async def get_categories(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {}


class _Activity:
    async def count_upcoming_public_events_by_place(
        self, place_ids: Sequence[UUID]
    ) -> Mapping[UUID, int]:
        return {PLACE: 3}


class _Media:
    async def get_images(self, media_ids: Any) -> Mapping[UUID, MediaImageValue]:
        return {
            media_id: MediaImageValue(media_id, f"https://cdn/{media_id}", None, 10, 10)
            for media_id in media_ids
            if media_id != HIDDEN
        }


def _run(record: PlaceRecord | None, *, signed_in: bool, locale: str = "en", **query: Any):
    use_case = GetPlaceUseCase(
        _Places(record),  # type: ignore[arg-type]
        _Catalogs(),  # type: ignore[arg-type]
        _Activity(),  # type: ignore[arg-type]
        _Media(),  # type: ignore[arg-type]
    )
    token = set_locale(locale)
    try:
        return asyncio.run(
            use_case.execute(
                GetPlaceQuery(
                    place_id=PLACE,
                    on_date=query.get("on_date"),
                    start_at=query.get("start_at"),
                    end_at=query.get("end_at"),
                    is_signed_in=signed_in,
                )
            )
        )
    finally:
        reset_locale(token)


def test_an_archived_place_is_returned_with_its_state_and_event_count() -> None:
    detail = _run(_record(), signed_in=True)

    assert detail.state == "archived"
    assert detail.card.upcoming_events_count == 3
    assert detail.card.name == "Coffee"
    assert detail.description == "About"


def test_a_guest_gets_no_directions_or_tips_and_a_user_gets_them() -> None:
    guest = _run(_record(), signed_in=False)
    user = _run(_record(), signed_in=True)

    assert (guest.how_to_get, guest.tips) == (None, None)
    assert (user.how_to_get, user.tips) == ("Bus", "Tip")


def test_an_empty_language_falls_back_to_ru() -> None:
    detail = _run(_record(), signed_in=True, locale="kk")

    assert detail.description == "Описание"
    assert detail.how_to_get == "Автобус"


def test_photos_keep_position_order_and_drop_images_that_do_not_resolve() -> None:
    detail = _run(_record(), signed_in=False)

    assert [photo.media_id for photo in detail.photos] == [COVER, SECOND]
    assert detail.photos[0].alt_text == "Photo"
    assert detail.card.cover is not None and detail.card.cover.media_id == COVER


def test_a_nature_place_has_no_weekly_hours_and_a_venue_without_hours_neither() -> None:
    nature = _run(_record(kind="nature", subtype="park", opening_hours=None), signed_in=False)
    no_hours = _run(_record(opening_hours=None), signed_in=False)

    assert nature.weekly_hours is None and nature.card.access is not None
    assert no_hours.weekly_hours is None


def test_weekly_hours_list_seven_days_monday_first() -> None:
    detail = _run(_record(), signed_in=False)

    assert detail.weekly_hours is not None
    assert len(detail.weekly_hours.days) == 7
    assert detail.weekly_hours.days[0][0].closes == "22:00"
    assert detail.weekly_hours.days[1] == ()


def test_an_unknown_place_is_not_found() -> None:
    with pytest.raises(PlaceNotFoundError):
        _run(None, signed_in=False)


def test_an_incomplete_or_reversed_interval_is_refused() -> None:
    with pytest.raises(PlaceQueryInvalidError):
        _run(_record(), signed_in=False, start_at=datetime(2026, 12, 7, 10, tzinfo=UTC))
    with pytest.raises(PlaceQueryInvalidError):
        _run(
            _record(),
            signed_in=False,
            start_at=datetime(2026, 12, 7, 10, tzinfo=UTC),
            end_at=datetime(2026, 12, 7, 9, tzinfo=UTC),
        )
