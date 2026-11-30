import asyncio
from uuid import UUID, uuid4

import pytest

from app.common.localization.service import reset_locale, set_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.modules.catalogs.application.use_cases.list_districts import ListDistrictsUseCase
from app.modules.catalogs.domain.entities import District
from app.modules.catalogs.domain.exceptions import CityNotFoundError

CITY_ID = uuid4()


class _Catalog:
    def __init__(self, *, active_city: bool = True, total: int = 1) -> None:
        self.active_city = active_city
        self.total = total
        self.calls: list[dict[str, object]] = []

    async def is_active_city(self, city_id: UUID) -> bool:
        return self.active_city

    async def list_active_districts(self, **kwargs: object) -> list[District]:
        self.calls.append(kwargs)
        return [District(uuid4(), CITY_ID, "almaly", "Almaly", 43.25, 76.9)]

    async def count_active_districts(self, city_id: UUID) -> int:
        return self.total


def _run(catalog: _Catalog, locale: str = "en", **values: object):
    token = set_locale(locale)
    try:
        request = BaseListRequest.model_validate(
            {"sort_key": "name", "sorting_method": "asc", **values}
        )
        return asyncio.run(ListDistrictsUseCase(catalog).execute(CITY_ID, request))
    finally:
        reset_locale(token)


def test_the_repository_gets_the_city_language_sort_and_window() -> None:
    catalog = _Catalog(total=45)

    page = _run(catalog, "kk", page_number=3, limit=20, sort_key="position", sorting_method="desc")

    assert catalog.calls == [
        {
            "city_id": CITY_ID,
            "language": "kk",
            "sort_key": "position",
            "sorting_method": SortingMethod.DESC,
            "offset": 40,
            "limit": 20,
        }
    ]
    assert page.pagination.total_pages == 3
    assert [district.slug for district in page.items] == ["almaly"]


def test_an_unknown_or_archived_city_is_city_not_found_before_any_list_query() -> None:
    catalog = _Catalog(active_city=False)

    with pytest.raises(CityNotFoundError) as raised:
        _run(catalog)

    assert raised.value.code == "CITY_NOT_FOUND"
    assert catalog.calls == []


@pytest.mark.parametrize("sort_key", ["created_at", "popularity", "slug"])
def test_an_unknown_sort_key_is_rejected_before_any_query(sort_key: str) -> None:
    catalog = _Catalog()

    with pytest.raises(InvalidSortKeyError) as raised:
        _run(catalog, sort_key=sort_key)

    assert raised.value.allowed_sort_keys == ["name", "position"]
    assert catalog.calls == []
