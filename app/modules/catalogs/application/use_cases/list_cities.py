from app.common.localization.service import get_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.catalogs.application.dto import CityPageDto
from app.modules.catalogs.domain.interfaces.repositories import CatalogRepository
from app.modules.catalogs.domain.rules.list_sorting import CITY_SORT_KEYS


class ListCitiesUseCase:
    """`catalogs_list_cities` (catalogs.yaml; BRQ-03 4.3, S3.1; BRQ-12 4.3; BRQ-14 A8).

    Guest-callable. Active cities only, named in the request language (ru when it is missing).
    Sort keys: `position`, `name`; any other is INVALID_SORT_KEY. No boundary, bounding box or
    state is ever read.
    """

    def __init__(self, catalogs: CatalogRepository) -> None:
        self._catalogs = catalogs

    async def execute(self, request: BaseListRequest) -> CityPageDto:
        if request.sort_key not in CITY_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(CITY_SORT_KEYS))
        items = await self._catalogs.list_active_cities(
            language=get_locale(),
            sort_key=request.sort_key,
            sorting_method=request.sorting_method,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        total = await self._catalogs.count_active_cities()
        return CityPageDto(
            items=tuple(items),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
