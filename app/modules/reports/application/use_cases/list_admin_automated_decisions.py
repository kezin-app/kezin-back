from app.common.pagination.schemas import SortingMethod
from app.modules.reports.application.dto import AdminAutomatedDecisionPageDto
from app.modules.reports.domain.entities import AdminAutomatedDecisionFilter
from app.modules.reports.domain.interfaces.repositories import AdminAutomatedDecisionRepository


class ListAdminAutomatedDecisionsUseCase:
    """`admin_reports_list_automated_decisions` (reports.admin.yaml; BRQ-11 S4, R7; BRQ-13 S3
    step 2, S9 step 2).

    Roles: super_admin, admin, moderator, support. Approval-only joining, invitation cooldowns and
    event auto-hides, filtered by user and status. Sort key `applied_at` (default); another key
    is INVALID_SORT_KEY. Lifting one is `admin_reports_create_action`. Reads only.
    """

    def __init__(self, decisions: AdminAutomatedDecisionRepository) -> None:
        self._decisions = decisions

    async def execute(
        self,
        filters: AdminAutomatedDecisionFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> AdminAutomatedDecisionPageDto:
        records, total = await self._decisions.list_decisions(
            filters,
            offset=offset,
            limit=limit,
            sort_key=sort_key,
            sorting_method=sorting_method,
        )
        return AdminAutomatedDecisionPageDto(items=tuple(records), total_items=total)
