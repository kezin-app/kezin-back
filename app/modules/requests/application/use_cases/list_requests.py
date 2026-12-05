from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import pagination_offset
from app.modules.requests.application.dto import RequestPageDto
from app.modules.requests.application.mappers.request_mapper import request_item_dto
from app.modules.requests.domain.enums import RequestType
from app.modules.requests.domain.interfaces.repositories import RequestRepository
from app.modules.requests.domain.rules.retention import completed_after

REQUEST_SORT_KEYS = ("created_at", "updated_at")


class ListRequestsUseCase:
    """`requests_list_requests` (BRQ-02 S8.1, S8.2, S8.3, S8.5, A17, R13, AC14; BRQ-05 R15, AC2;
    BRQ-11 S2.1, AC12, AC13). Only the caller's rows; `group=active` is `under_review`,
    `completed` every other status; completed rows past 12 months are left out at read time;
    an empty list is a valid answer. One clock read."""

    def __init__(self, requests: RequestRepository, clock: Clock = utc_now) -> None:
        self._requests = requests
        self._clock = clock

    async def execute(
        self,
        user_id: UUID,
        request: BaseListRequest,
        *,
        active: bool | None,
        request_type: RequestType | None,
    ) -> RequestPageDto:
        if request.sort_key not in REQUEST_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(REQUEST_SORT_KEYS))
        rows, total = await self._requests.list_for_user(
            user_id,
            active=active,
            request_type=request_type,
            sort_key=request.sort_key,
            descending=request.sorting_method is SortingMethod.DESC,
            offset=pagination_offset(request),
            limit=request.limit,
            completed_after=completed_after(self._clock()),
        )
        return RequestPageDto(
            items=tuple(request_item_dto(row) for row in rows),
            page=request.page_number,
            limit=request.limit,
            total_items=total,
        )
