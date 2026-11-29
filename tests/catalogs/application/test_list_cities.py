import asyncio
from uuid import uuid4

import pytest

from app.common.localization.service import reset_locale, set_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.modules.catalogs.application.use_cases.list_cities import ListCitiesUseCase
from app.modules.catalogs.domain.entities import City


class _Catalog:
    def __init__(self, total: int = 1) -> None:
        self.total = total
        self.calls: list[dict[str, object]] = []

    async def list_active_cities(self, **kwargs: object) -> list[City]:
        self.calls.append(kwargs)
        return [City(uuid4(), "almaty", "Almaty", True, 43.25, 76.9)]

    async def count_active_cities(self) -> int:
        return self.total


def _run(catalog: _Catalog, locale: str = "en", **values: object):
    token = set_locale(locale)
    try:
        request = BaseListRequest.model_validate(
            {"sort_key": "position", "sorting_method": "asc", **values}
        )
        return asyncio.run(ListCitiesUseCase(catalog).execute(request))
    finally:
        reset_locale(token)


def test_the_repository_gets_the_language_sort_and_window() -> None:
    catalog = _Catalog(total=45)

    page = _run(catalog, "kk", page_number=3, limit=20, sort_key="name", sorting_method="desc")

    assert catalog.calls == [
        {
            "language": "kk",
            "sort_key": "name",
            "sorting_method": SortingMethod.DESC,
            "offset": 40,
            "limit": 20,
        }
    ]
    assert page.pagination.total_pages == 3
    assert [city.slug for city in page.items] == ["almaty"]


@pytest.mark.parametrize("sort_key", ["created_at", "popularity", "slug"])
def test_an_unknown_sort_key_is_rejected_before_any_query(sort_key: str) -> None:
    catalog = _Catalog()

    with pytest.raises(InvalidSortKeyError) as raised:
        _run(catalog, sort_key=sort_key)

    assert raised.value.allowed_sort_keys == ["position", "name"]
    assert catalog.calls == []
