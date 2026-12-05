from uuid import UUID

from app.common.admin.audit import AdminAuditContext, audit_access
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.media import MediaReader
from app.common.contracts.people import PersonReader
from app.modules.reports.application.dto import AdminCaseDetailDto
from app.modules.reports.application.operations.build_admin_case_detail_operation import (
    build_admin_case_detail,
)
from app.modules.reports.domain.interfaces.repositories import (
    AdminActionRepository,
    AdminCaseRepository,
)


class GetAdminCaseUseCase:
    """`admin_reports_get_case` (reports.admin.yaml; BRQ-13 S1 step 3, R5, R7, A3; BRQ-11 S1
    step 3, A7).

    Roles: super_admin, admin, moderator, support (read-only). The access entry (`case_view`) is
    written first, in its own committed unit of work, so it exists when the read then fails (an
    unknown case answers REPORT_CASE_NOT_FOUND after the entry). Reads only; one clock reading.
    """

    def __init__(
        self,
        cases: AdminCaseRepository,
        actions: AdminActionRepository,
        people: PersonReader,
        accounts: AccountReader,
        media: MediaReader,
        audit: AdminAuditContext,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._actions = actions
        self._people = people
        self._accounts = accounts
        self._media = media
        self._audit = audit
        self._clock = clock

    async def execute(self, principal: StaffPrincipal, case_id: UUID) -> AdminCaseDetailDto:
        await audit_access(
            self._audit,
            principal,
            access_kind="case_view",
            object_type="report_case",
            object_id=case_id,
            reason=None,
            case_id=case_id,
        )
        return await build_admin_case_detail(
            case_id,
            cases=self._cases,
            actions=self._actions,
            people=self._people,
            accounts=self._accounts,
            media=self._media,
            now=self._clock(),
        )
