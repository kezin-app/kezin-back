from uuid import UUID

from app.common.localization.service import get_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.catalogs.application.dto import DistrictPageDto
from app.modules.catalogs.domain.exceptions import CityNotFoundError
from app.modules.catalogs.domain.interfaces.repositories import CatalogRepository
from app.modules.catalogs.domain.rules.list_sorting import DISTRICT_SORT_KEYS


class ListDistrictsUseCase:
    """`catalogs_list_districts` (catalogs.yaml; BRQ-03 S1.2, S6.2, AC11; BRQ-12 S2, A8).

    Guest-callable. Active districts of an active city, named in the request language (ru when
    it is missing). Sort keys: `name` (default), `position`; any other is INVALID_SORT_KEY,
    checked before the city. An unknown or archived city is CITY_NOT_FOUND. The boundary is
    never read.
    """

    def __init__(self, catalogs: CatalogRepository) -> None:
        self._catalogs = catalogs

    async def execute(self, city_id: UUID, request: BaseListRequest) -> DistrictPageDto:
        if request.sort_key not in DISTRICT_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(DISTRICT_SORT_KEYS))
        if not await self._catalogs.is_active_city(city_id):
            raise CityNotFoundError
        items = await self._catalogs.list_active_districts(
            city_id=city_id,
            language=get_locale(),
            sort_key=request.sort_key,
            sorting_method=request.sorting_method,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        total = await self._catalogs.count_active_districts(city_id)
        return DistrictPageDto(
            items=tuple(items),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
