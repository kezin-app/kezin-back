from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.media import MediaReader
from app.common.contracts.people import PersonReader
from app.modules.reports.application.dto import AdminCaseDetailDto
from app.modules.reports.application.operations.build_admin_case_detail_operation import (
    build_admin_case_detail,
)
from app.modules.reports.domain.enums import CaseStatus, Severity
from app.modules.reports.domain.exceptions import (
    AdminReportCaseClosedError,
    ReportCaseNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import (
    AdminActionRepository,
    AdminCaseRepository,
    UnitOfWork,
)
from app.modules.reports.domain.rules.deadlines import triage_target_due_at


class TriageAdminCaseUseCase:
    """`admin_reports_triage_case` (reports.admin.yaml; BRQ-13 S1 step 4, R1, R5, 4.6).

    Roles: super_admin, admin, moderator. Order: lock the case (REPORT_CASE_NOT_FOUND,
    ADMIN_REPORT_CASE_CLOSED), set the severity and recompute the target deadline from the
    case's creation (S1–S2 5 days, S3–S4 10 days; appeals and event reviews keep theirs), move
    `received` to `triaged` with a history row, audit last, commit. The legal deadline never
    changes (BRQ-11 R3). A later status keeps its status and only takes the new severity. The
    S1 interim measure is a separate `admin_reports_create_action` call. One clock reading.
    """

    def __init__(
        self,
        cases: AdminCaseRepository,
        actions: AdminActionRepository,
        people: PersonReader,
        accounts: AccountReader,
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
        self._media = media
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, case_id: UUID, severity: Severity, note: str | None
    ) -> AdminCaseDetailDto:
        now = self._clock()
        try:
            case = await self._cases.lock_case(case_id)
            if case is None:
                raise ReportCaseNotFoundError
            if case.status is CaseStatus.CLOSED:
                raise AdminReportCaseClosedError
            await self._cases.apply_triage(
                case_id,
                severity=severity,
                target_due_at=triage_target_due_at(case.kind, severity, case.created_at),
                moves_to_triaged=case.status is CaseStatus.RECEIVED,
                staff_id=principal.user_id,
                now=now,
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="reports.case.triage",
                module="reports",
                object_type="report_case",
                object_id=case_id,
                case_id=case_id,
                reason=note,
                details={
                    "severity": severity.value,
                    "previous_severity": None if case.severity is None else case.severity.value,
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
