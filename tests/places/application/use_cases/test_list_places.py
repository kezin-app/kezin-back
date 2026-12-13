import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.catalogs import CatalogItemValue
from app.common.localization.service import reset_locale, set_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.modules.places.application.dto import ListPlacesQuery
from app.modules.places.application.use_cases.list_places import ListPlacesUseCase
from app.modules.places.domain.entities import HoursException, PlaceFilters, PlacePhoto, PlaceRecord
from app.modules.places.domain.exceptions import CityInvalidError, PlaceQueryInvalidError

CITY = uuid4()
A, B, C = (uuid4() for _ in range(3))


def _record(place_id: UUID, name: str) -> PlaceRecord:
    return PlaceRecord(
        id=place_id,
        city_id=CITY,
        district_id=None,
        kind="venue",
        subtype="cafe",
        name_ru=name,
        name_kk="",
        name_en="",
        short_description=None,
        description=None,
        address="Abay 1",
        lat=43.25,
        lng=76.92,
        opening_hours=None,
        access_season_text=None,
        access_season_start=None,
        access_season_end=None,
        access_entry_text=None,
        access_pass_required=False,
        how_to_get=None,
        tips=None,
        checked_at=None,
        state="active",
        updated_at=datetime(2026, 11, 1, tzinfo=UTC),
    )


class _Places:
    async def get_places(self, place_ids: Sequence[UUID]) -> Mapping[UUID, PlaceRecord]:
        names = {A: "Alpha", B: "Bravo", C: "Charlie"}
        return {pid: _record(pid, names[pid]) for pid in place_ids}

    async def get_covers(self, place_ids: Sequence[UUID]) -> Mapping[UUID, PlacePhoto]:
        return {}

    async def get_exceptions(
        self, place_ids: Sequence[UUID], first: date, last: date
    ) -> Mapping[UUID, Mapping[date, HoursException]]:
        return {}


class _Lists:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def list_ids_by_name(
        self, filters: PlaceFilters, *, descending: bool, offset: int, limit: int | None
    ) -> list[UUID]:
        self.calls.append(("name", {"descending": descending, "offset": offset, "limit": limit}))
        ids = [A, B, C]
        ids = ids[::-1] if descending else ids
        return ids[offset : None if limit is None else offset + limit]

    async def list_ids_by_distance(self, filters: PlaceFilters, **kwargs: Any) -> list[UUID]:
        self.calls.append(("distance", kwargs))
        return [C, A]

    async def count(self, filters: PlaceFilters) -> int:
        return 3


class _Catalogs:
    def __init__(self, active: bool = True) -> None:
        self.active = active

    async def get_default_city_id(self) -> UUID:
        return CITY

    async def get_cities(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {i: CatalogItemValue(i, "Almaty", "almaty", self.active) for i in ids if i == CITY}

    async def get_districts(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {}

    async def get_city_bbox(self, city_id: UUID) -> tuple[float, float, float, float] | None:
        return (76.0, 43.0, 77.0, 44.0)


class _Activity:
    def __init__(self, counts: Mapping[UUID, int]) -> None:
        self.counts = counts
        self.asked: list[list[UUID]] = []

    async def count_upcoming_public_events_by_place(
        self, place_ids: Sequence[UUID]
    ) -> Mapping[UUID, int]:
        self.asked.append(list(place_ids))
        return {pid: self.counts.get(pid, 0) for pid in place_ids}


class _Media:
    async def get_images(self, media_ids: Any) -> Mapping[UUID, Any]:
        return {}


def _query(**values: Any) -> ListPlacesQuery:
    sorting = values.pop("sorting_method", None)
    base: dict[str, Any] = {
        "request": BaseListRequest.model_validate(
            {
                "sort_key": values.pop("sort_key", "popularity"),
                "limit": values.pop("limit", 20),
                "page_number": values.pop("page_number", 1),
                "sorting_method": sorting or "desc",
            }
        ),
        "sorting_method": sorting,
        "city_id": None,
        "kind": None,
        "category_id": None,
        "q": None,
        "near_lat": None,
        "near_lng": None,
        "on_date": None,
        "start_at": None,
        "end_at": None,
    }
    base.update(values)
    return ListPlacesQuery(**base)


def _run(
    query: ListPlacesQuery,
    *,
    counts: Mapping[UUID, int] | None = None,
    lists: _Lists | None = None,
    catalogs: _Catalogs | None = None,
):
    use_case = ListPlacesUseCase(
        _Places(),  # type: ignore[arg-type]
        lists or _Lists(),  # type: ignore[arg-type]
        catalogs or _Catalogs(),  # type: ignore[arg-type]
        _Activity(counts or {}),  # type: ignore[arg-type]
        _Media(),  # type: ignore[arg-type]
    )
    token = set_locale("ru")
    try:
        return asyncio.run(use_case.execute(query))
    finally:
        reset_locale(token)


def _names(page) -> list[str]:  # type: ignore[no-untyped-def]
    return [item.name for item in page.items]


def test_popularity_orders_by_upcoming_events_then_name() -> None:
    page = _run(_query(), counts={A: 1, B: 4, C: 4})

    assert _names(page) == ["Bravo", "Charlie", "Alpha"]
    assert [item.upcoming_events_count for item in page.items] == [4, 4, 1]
    assert page.pagination.total_items == 3


def test_popularity_ascending_puts_the_quietest_first() -> None:
    page = _run(_query(sorting_method=SortingMethod.ASC), counts={A: 1, B: 4, C: 0})

    assert _names(page) == ["Charlie", "Alpha", "Bravo"]


def test_popularity_is_cut_into_pages_after_sorting() -> None:
    page = _run(_query(limit=1, page_number=2), counts={A: 1, B: 4, C: 2})

    assert _names(page) == ["Charlie"]
    assert page.pagination.total_pages == 3


def test_name_sort_is_ascending_by_default_and_counts_only_the_page() -> None:
    lists = _Lists()

    page = _run(_query(sort_key="name", limit=2), lists=lists)

    assert _names(page) == ["Alpha", "Bravo"]
    assert lists.calls == [("name", {"descending": False, "offset": 0, "limit": 2})]


def test_distance_without_a_point_uses_the_city_centre_ascending() -> None:
    lists = _Lists()

    _run(_query(sort_key="distance"), lists=lists)

    _, call = lists.calls[0]
    assert (call["near_lat"], call["near_lng"]) == (43.5, 76.5)
    assert call["descending"] is False


def test_the_near_point_is_rounded_to_two_decimals() -> None:
    lists = _Lists()

    _run(_query(sort_key="distance", near_lat=43.256789, near_lng=76.928611), lists=lists)

    _, call = lists.calls[0]
    assert (call["near_lat"], call["near_lng"]) == (43.26, 76.93)


def test_an_unknown_sort_key_is_refused() -> None:
    with pytest.raises(InvalidSortKeyError):
        _run(_query(sort_key="rating"))


def test_an_inactive_city_is_invalid() -> None:
    with pytest.raises(CityInvalidError):
        _run(_query(), catalogs=_Catalogs(active=False))
    with pytest.raises(CityInvalidError):
        _run(_query(city_id=uuid4()))


@pytest.mark.parametrize(
    "values",
    [
        {"near_lat": 43.2},
        {"near_lng": 76.9},
        {"start_at": datetime(2026, 12, 7, 10, tzinfo=UTC)},
        {
            "start_at": datetime(2026, 12, 7, 10, tzinfo=UTC),
            "end_at": datetime(2026, 12, 7, 9, tzinfo=UTC),
        },
    ],
)
def test_incomplete_or_reversed_pairs_are_validation_errors(values: dict[str, Any]) -> None:
    with pytest.raises(PlaceQueryInvalidError):
        _run(_query(**values))
