"""Paging and sorting of admin lists (CONVENTIONS "Lists"; `INVALID_SORT_KEY`).

An admin list names its allowed sort keys once, as a mapping from key to column. A key outside
the mapping is `INVALID_SORT_KEY` (422) whatever the list's default is.
"""

from collections.abc import Callable, Sequence
from typing import Any

from fastapi import Query
from sqlalchemy.sql import Select

from app.common.pagination.schemas import (
    PaginatedResponse,
    PaginationParams,
    SortingMethod,
    build_base_list_request,
)
from app.common.pagination.sqlalchemy import SortColumns, apply_sorting
from app.common.pagination.utils import build_pagination_meta, pagination_offset


def admin_paging(
    default_sort_key: str,
    default_sorting_method: SortingMethod = SortingMethod.DESC,
) -> Callable[..., PaginationParams]:
    """Query dependency of the four list parameters with the list's own default order."""

    def dependency(
        page_number: int = Query(1, ge=1),
        limit: int = Query(20, ge=1, le=100),
        sorting_method: SortingMethod = Query(default_sorting_method),
        sort_key: str = Query(default_sort_key, min_length=1),
    ) -> PaginationParams:
        return build_base_list_request(
            PaginationParams,
            page_number=page_number,
            limit=limit,
            sorting_method=sorting_method,
            sort_key=sort_key,
        )

    return dependency


def sort_admin_query(
    statement: Select[Any],
    params: PaginationParams,
    sort_columns: SortColumns,
    *,
    tie_breakers: Sequence[Any] = (),
) -> Select[Any]:
    """The statement ordered by the requested key, then by `tie_breakers` (columns, ascending)
    so a page boundary is stable. Raises `InvalidSortKeyError` for a key outside `sort_columns`."""
    ordered = apply_sorting(
        statement,
        sort_key=params.sort_key,
        sorting_method=params.sorting_method,
        sort_columns=sort_columns,
    )
    return ordered.order_by(*tie_breakers) if tie_breakers else ordered


def page_admin_query(statement: Select[Any], params: PaginationParams) -> Select[Any]:
    return statement.offset(pagination_offset(params)).limit(params.limit)


def build_admin_page[Item](
    items: Sequence[Item], params: PaginationParams, total_items: int
) -> PaginatedResponse[Item]:
    return PaginatedResponse[Item](
        items=list(items),
        pagination=build_pagination_meta(
            page=params.page_number, limit=params.limit, total_items=total_items
        ),
    )
