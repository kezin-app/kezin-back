from uuid import UUID

from app.common.contracts.event_activity import EventActivityReader
from app.common.localization.service import get_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.catalogs.application.dto import CategoryPageDto
from app.modules.catalogs.domain.interfaces.repositories import CatalogRepository
from app.modules.catalogs.domain.rules.list_sorting import (
    CATEGORY_SORT_KEYS,
    POPULARITY_SORT_KEY,
)


class ListCategoriesUseCase:
    """`catalogs_list_categories` (catalogs.yaml; BRQ-03 S3, S4.1, S1.4; BRQ-04 S1.2, 4.7;
    BRQ-12 S2; BRQ-14 R3).

    Guest-callable. Active categories named in the request language (ru when it is missing).
    Sort keys: `position` (default), `popularity`, `name`; any other is INVALID_SORT_KEY.
    `popularity` orders by the upcoming Published Public Events of `city_id` (the default city
    when omitted) that `EventActivityReader` counts; a city without counts, an unknown city
    included, leaves every count at zero. Equal counts keep the `position` order (D-E4-3), also
    in the descending direction. Categories are few, so popularity sorts the whole list and
    then pages it.
    """

    def __init__(self, catalogs: CatalogRepository, activity: EventActivityReader) -> None:
        self._catalogs = catalogs
        self._activity = activity

    async def execute(self, request: BaseListRequest, city_id: UUID | None) -> CategoryPageDto:
        if request.sort_key not in CATEGORY_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(CATEGORY_SORT_KEYS))
        language = get_locale()
        offset = pagination_offset(request)
        if request.sort_key == POPULARITY_SORT_KEY:
            everything = await self._catalogs.list_active_categories(
                language=language,
                sort_key="position",
                sorting_method=SortingMethod.ASC,
                offset=0,
                limit=None,
            )
            counts = await self._activity.count_upcoming_public_events_by_category(
                city_id or await self._catalogs.get_default_city_id()
            )
            ranked = sorted(
                everything,
                key=lambda category: counts.get(category.id, 0),
                reverse=request.sorting_method == SortingMethod.DESC,
            )
            items, total = ranked[offset : offset + request.limit], len(ranked)
        else:
            items = await self._catalogs.list_active_categories(
                language=language,
                sort_key=request.sort_key,
                sorting_method=request.sorting_method,
                offset=offset,
                limit=request.limit,
            )
            total = await self._catalogs.count_active_categories()
        return CategoryPageDto(
            items=tuple(items),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
