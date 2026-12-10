from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.media import MediaReader
from app.common.contracts.people import PersonReader
from app.common.contracts.staff_credentials import StaffCredentialReader
from app.modules.reports.application.dto import AdminCaseDetailDto
from app.modules.reports.application.operations.build_admin_case_detail_operation import (
    build_admin_case_detail,
)
from app.modules.reports.domain.enums import CaseStatus
from app.modules.reports.domain.exceptions import (
    AdminReportAssigneeInvalidError,
    AdminReportCaseClosedError,
    ReportCaseNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import (
    AdminActionRepository,
    AdminCaseRepository,
    UnitOfWork,
)
from app.modules.reports.domain.rules.assignable_staff import is_assignable


class AssignAdminCaseUseCase:
    """`admin_reports_assign_case` (reports.admin.yaml; BRQ-13 4.7 case.assignee, S1).

    Roles: super_admin, admin, moderator. Order: lock the case (REPORT_CASE_NOT_FOUND,
    ADMIN_REPORT_CASE_CLOSED), check the assignee is an enabled, active moderator, admin or super_admin
    (ADMIN_REPORT_ASSIGNEE_INVALID; null unassigns), set it on the case or, for a grouped case,
    on every open member case of the group, audit last, commit. One clock reading.
    """

    def __init__(
        self,
        cases: AdminCaseRepository,
        actions: AdminActionRepository,
        people: PersonReader,
        accounts: AccountReader,
        credentials: StaffCredentialReader,
        media: MediaReader,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._actions = actions
        self._people = people
        self._accounts = accounts
        self._credentials = credentials
        self._media = media
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, case_id: UUID, assignee_staff_id: UUID | None
    ) -> AdminCaseDetailDto:
        now = self._clock()
        try:
            case = await self._cases.lock_case(case_id)
            if case is None:
                raise ReportCaseNotFoundError
            if case.status is CaseStatus.CLOSED:
                raise AdminReportCaseClosedError
            if assignee_staff_id is not None:
                await self._check_assignee(assignee_staff_id)
            case_ids = (
                [case_id]
                if case.group_id is None
                else await self._cases.open_member_case_ids(case.group_id)
            )
            await self._cases.set_assignee(case_ids, assignee_staff_id)
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="reports.case.assign",
                module="reports",
                object_type="report_case",
                object_id=case_id,
                case_id=case_id,
                details={
                    "assignee_staff_id": None
                    if assignee_staff_id is None
                    else str(assignee_staff_id),
                    "group_id": None if case.group_id is None else str(case.group_id),
                    "case_count": len(case_ids),
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return await build_admin_case_detail(
            case_id,
            cases=self._cases,
            actions=self._actions,
            people=self._people,
            accounts=self._accounts,
            media=self._media,
            now=now,
        )

    async def _check_assignee(self, staff_id: UUID) -> None:
        summary = await self._accounts.get_account_summary(staff_id)
        if summary is None:
            raise AdminReportAssigneeInvalidError
        state = (await self._credentials.get_staff_accounts([staff_id])).get(staff_id)
        if not is_assignable(
            summary.role, summary.status, None if state is None else state.account_state
        ):
            raise AdminReportAssigneeInvalidError
