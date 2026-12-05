import asyncio
from datetime import date, timedelta

import pytest

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.analytics.application.use_cases.list_kz_user_counts import (
    ListKzUserCountsUseCase,
)
from app.modules.analytics.domain.exceptions import AnalyticsRangeInvalidError
from tests.analytics.kz_count_fakes import InMemoryKzCounts, stored

FIRST = date(2026, 11, 1)
ROWS = [stored(FIRST + timedelta(days=offset), offset) for offset in range(5)]


def _params(**values: object) -> PaginationParams:
    defaults: dict[str, object] = {
        "page_number": 1,
        "limit": 20,
        "sorting_method": SortingMethod.DESC,
        "sort_key": "day",
    }
    return PaginationParams.model_validate({**defaults, **values})


def test_pages_are_ordered_by_day_within_the_range() -> None:
    use_case = ListKzUserCountsUseCase(InMemoryKzCounts(ROWS))

    newest = asyncio.run(use_case.execute(FIRST, FIRST + timedelta(days=3), _params(limit=2)))
    oldest = asyncio.run(
        use_case.execute(
            FIRST,
            FIRST + timedelta(days=3),
            _params(limit=2, page_number=2, sorting_method=SortingMethod.ASC),
        )
    )

    assert [row.count for row in newest.items] == [3, 2]
    assert newest.total_items == 4
    assert [row.count for row in oldest.items] == [2, 3]
    assert (oldest.page_number, oldest.limit) == (2, 2)


def test_an_unknown_sort_key_is_refused() -> None:
    use_case = ListKzUserCountsUseCase(InMemoryKzCounts(ROWS))

    with pytest.raises(InvalidSortKeyError):
        asyncio.run(use_case.execute(FIRST, FIRST, _params(sort_key="count")))


def test_an_invalid_range_is_refused_before_the_sort_key() -> None:
    use_case = ListKzUserCountsUseCase(InMemoryKzCounts(ROWS))

    with pytest.raises(AnalyticsRangeInvalidError):
        asyncio.run(use_case.execute(FIRST, FIRST - timedelta(days=1), _params(sort_key="x")))
