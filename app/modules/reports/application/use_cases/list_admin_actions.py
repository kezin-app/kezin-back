from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.common.pagination.schemas import SortingMethod
from app.modules.reports.application.dto import AdminActionPageDto
from app.modules.reports.application.operations.load_admin_action_dtos_operation import (
    load_admin_action_dtos,
)
from app.modules.reports.domain.entities import AdminActionFilter
from app.modules.reports.domain.interfaces.repositories import AdminActionRepository


class ListAdminActionsUseCase:
    """`admin_reports_list_actions` (reports.admin.yaml; BRQ-13 S3 step 2, S9 step 2, R5, R6).

    Roles: super_admin, admin, moderator, support. The immutable action log by subject, case or
    target; the status filter is derived at one clock reading. Sort key `created_at` (default).
    Reads only.
    """

    def __init__(
        self,
        actions: AdminActionRepository,
        people: PersonReader,
        accounts: AccountReader,
        clock: Clock = utc_now,
    ) -> None:
        self._actions = actions
        self._people = people
        self._accounts = accounts
        self._clock = clock

    async def execute(
        self,
        filters: AdminActionFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> AdminActionPageDto:
        now = self._clock()
        records, total = await self._actions.list_actions(
            filters,
            now=now,
            offset=offset,
            limit=limit,
            sort_key=sort_key,
            sorting_method=sorting_method,
        )
        items = await load_admin_action_dtos(
            records, people=self._people, accounts=self._accounts, now=now
        )
        return AdminActionPageDto(items=items, total_items=total)
