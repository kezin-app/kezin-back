from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.modules.reports.application.dto import AdminActionDto
from app.modules.reports.application.operations.load_admin_action_dtos_operation import (
    load_admin_action_dtos,
)
from app.modules.reports.domain.exceptions import ReportDecisionNotFoundError
from app.modules.reports.domain.interfaces.repositories import AdminActionRepository


class GetAdminActionUseCase:
    """`admin_reports_get_action` (reports.admin.yaml; BRQ-13 R6, AC6, 4.7 moderationAction).

    Roles: super_admin, admin, moderator, support. One action with its derived status;
    REPORT_DECISION_NOT_FOUND when it does not exist. Reads only; not access-logged.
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

    async def execute(self, action_id: UUID) -> AdminActionDto:
        record = await self._actions.get(action_id)
        if record is None:
            raise ReportDecisionNotFoundError
        (dto,) = await load_admin_action_dtos(
            [record], people=self._people, accounts=self._accounts, now=self._clock()
        )
        return dto
