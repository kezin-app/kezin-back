from app.common.clock import Clock, utc_now
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.incidents.application.dto import IncidentPageDto, ListIncidentsQuery
from app.modules.incidents.application.mappers.incident_mapper import incident_summary_dto
from app.modules.incidents.domain.entities import IncidentListFilter
from app.modules.incidents.domain.interfaces.repositories import IncidentRepository


class ListIncidentsUseCase:
    """`admin_incidents_list_incidents` (incidents.admin.yaml; BRQ-13 S5, 4.6).

    Roles: super_admin, admin. Optional `status` filter; sort keys `discovered_at` (default)
    and `authority_due_at`, anything else `INVALID_SORT_KEY`. `is_authority_overdue` is computed
    for every row from one clock read (SPEC DEC-I7; NFR-11: the client never computes it).
    """

    def __init__(self, incidents: IncidentRepository, clock: Clock = utc_now) -> None:
        self._incidents = incidents
        self._clock = clock

    async def execute(self, query: ListIncidentsQuery) -> IncidentPageDto:
        now = self._clock()
        request = query.request
        rows, total = await self._incidents.list_page(
            IncidentListFilter(status=query.status),
            sort_key=request.sort_key,
            sorting_method=request.sorting_method,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        return IncidentPageDto(
            items=tuple(incident_summary_dto(row, now) for row in rows),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
