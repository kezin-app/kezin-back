from app.common.pagination.schemas import PaginationParams
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.app_configs.application.dto import AdminCalendarDayPageDto, CalendarDayFilter
from app.modules.app_configs.domain.interfaces.repositories import AdminCalendarDayRepository


class ListCalendarDaysUseCase:
    """`admin_app_configs_list_calendar_days` (app_configs.admin.yaml; BRQ-13 R2, AC2).

    Roles: super_admin, admin, moderator, support (read-only). Rows with `from <= day <= to`
    (either bound alone works; `from` after `to` is an empty page, not an error). Sorted by `day`
    only (else `INVALID_SORT_KEY`). Not access-logged: the calendar is not personal data. No
    commit.
    """

    def __init__(self, calendar: AdminCalendarDayRepository) -> None:
        self._calendar = calendar

    async def execute(
        self, day_filter: CalendarDayFilter, request: PaginationParams
    ) -> AdminCalendarDayPageDto:
        rows, total = await self._calendar.list_page(
            first=day_filter.first,
            last=day_filter.last,
            sort_key=request.sort_key,
            sorting_method=request.sorting_method,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        return AdminCalendarDayPageDto(
            items=tuple(rows),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
