import asyncio
from collections.abc import Mapping, Sequence
from uuid import UUID, uuid4

import pytest

from app.common.localization.service import reset_locale, set_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.modules.catalogs.application.use_cases.list_categories import ListCategoriesUseCase
from app.modules.catalogs.domain.entities import Category
from app.modules.catalogs.infrastructure.integrations.empty_event_activity_reader import (
    EmptyEventActivityReader,
)

DEFAULT_CITY = uuid4()
CHESS, HIKING, JAZZ, RUN = (uuid4() for _ in range(4))
# In `position` order: chess, hiking, jazz, run.
CATEGORIES = [
    Category(CHESS, "chess", "Chess", 0),
    Category(HIKING, "hiking", "Hiking", 1),
    Category(JAZZ, "jazz", "Jazz", 2),
    Category(RUN, "run", "Run", 3),
]


class _Catalog:
    def __init__(self, total: int = 4) -> None:
        self.total = total
        self.calls: list[dict[str, object]] = []

    async def list_active_categories(self, **kwargs: object) -> list[Category]:
        self.calls.append(kwargs)
        limit = kwargs["limit"]
        return CATEGORIES if limit is None else CATEGORIES[: int(limit)]  # type: ignore[call-overload]

    async def count_active_categories(self) -> int:
        return self.total

    async def get_default_city_id(self) -> UUID:
        return DEFAULT_CITY


class _Activity:
    def __init__(self, counts: Mapping[UUID, int]) -> None:
        self.counts = counts
        self.cities: list[UUID] = []

    async def count_upcoming_public_events_by_place(
        self, place_ids: Sequence[UUID]
    ) -> Mapping[UUID, int]:
        raise AssertionError("categories never count by place")

    async def count_upcoming_public_events_by_category(self, city_id: UUID) -> Mapping[UUID, int]:
        self.cities.append(city_id)
        return self.counts


def _run(
    catalog: _Catalog,
    activity: object | None = None,
    city_id: UUID | None = None,
    locale: str = "en",
    **values: object,
):
    token = set_locale(locale)
    try:
        request = BaseListRequest.model_validate(
            {"sort_key": "position", "sorting_method": "asc", **values}
        )
        use_case = ListCategoriesUseCase(catalog, activity or _Activity({}))  # type: ignore[arg-type]
        return asyncio.run(use_case.execute(request, city_id))
    finally:
        reset_locale(token)


def _slugs(page) -> list[str]:
    return [category.slug for category in page.items]


def test_position_and_name_are_paged_by_the_repository() -> None:
    catalog = _Catalog(total=45)

    page = _run(
        catalog, locale="kk", page_number=3, limit=20, sort_key="name", sorting_method="desc"
    )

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


def test_position_sort_does_not_read_the_event_counts() -> None:
    activity = _Activity({})

    _run(_Catalog(), activity)

    assert activity.cities == []


def test_popularity_descending_puts_the_busiest_category_first() -> None:
    activity = _Activity({RUN: 5, JAZZ: 2, HIKING: 2})

    page = _run(_Catalog(), activity, sort_key="popularity", sorting_method="desc")

    assert _slugs(page) == ["run", "hiking", "jazz", "chess"]  # the 2-2 tie keeps position order
    assert page.pagination.total_items == 4


def test_popularity_ascending_puts_the_quietest_first_ties_by_position() -> None:
    activity = _Activity({RUN: 5, JAZZ: 2, HIKING: 2})

    page = _run(_Catalog(), activity, sort_key="popularity")

    assert _slugs(page) == ["chess", "hiking", "jazz", "run"]


def test_all_zero_counts_fall_back_to_position_in_both_directions() -> None:
    for method in ("asc", "desc"):
        page = _run(_Catalog(), _Activity({}), sort_key="popularity", sorting_method=method)

        assert _slugs(page) == ["chess", "hiking", "jazz", "run"]


def test_the_interim_adapter_gives_the_position_order() -> None:
    page = _run(
        _Catalog(), EmptyEventActivityReader(), sort_key="popularity", sorting_method="desc"
    )

    assert _slugs(page) == ["chess", "hiking", "jazz", "run"]


def test_popularity_pages_after_sorting() -> None:
    activity = _Activity({RUN: 5, JAZZ: 2})

    page = _run(
        _Catalog(), activity, sort_key="popularity", sorting_method="desc", page_number=2, limit=2
    )

    assert _slugs(page) == ["chess", "hiking"]
    assert page.pagination.total_items == 4
    assert page.pagination.has_previous


def test_the_default_city_counts_when_city_id_is_omitted() -> None:
    activity = _Activity({})

    _run(_Catalog(), activity, sort_key="popularity")

    assert activity.cities == [DEFAULT_CITY]


def test_a_given_city_is_counted_as_is() -> None:
    activity = _Activity({})
    city = uuid4()

    _run(_Catalog(), activity, city_id=city, sort_key="popularity")

    assert activity.cities == [city]


def test_an_unknown_sort_key_is_refused_before_any_read() -> None:
    catalog = _Catalog()

    with pytest.raises(InvalidSortKeyError):
        _run(catalog, sort_key="created_at")

    assert catalog.calls == []
