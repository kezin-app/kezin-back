from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.common.exceptions.base import InvalidDependencyStateError
from app.modules.reports.application.dto import AdminPoliceReportDto, RecordPoliceReportCommand
from app.modules.reports.application.operations.load_staff_refs_operation import load_staff_refs
from app.modules.reports.domain.exceptions import ReportCaseNotFoundError
from app.modules.reports.domain.interfaces.repositories import AdminCaseRepository, UnitOfWork


class RecordPoliceReportUseCase:
    """`admin_reports_record_police_report` (reports.admin.yaml; BRQ-13 A9, R6; BRQ-11 R5).

    Roles: super_admin, admin, moderator. The report itself is made outside Kezin; this records
    its reference and time. Any case status, a closed one included. Order: lock the case
    (REPORT_CASE_NOT_FOUND), insert the immutable record, audit last, commit. A case with a
    police report is skipped by the retention purge. One clock reading.
    """

    def __init__(
        self,
        cases: AdminCaseRepository,
        people: PersonReader,
        accounts: AccountReader,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._people = people
        self._accounts = accounts
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, case_id: UUID, command: RecordPoliceReportCommand
    ) -> AdminPoliceReportDto:
        now = self._clock()
        try:
            if await self._cases.lock_case(case_id) is None:
                raise ReportCaseNotFoundError
            report = await self._cases.add_police_report(
                case_id,
                police_report_ref=command.police_report_ref,
                reported_at=command.reported_at,
                note=command.note,
                staff_id=principal.user_id,
                now=now,
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="reports.case.record_police_report",
                module="reports",
                object_type="report_case",
                object_id=case_id,
                case_id=case_id,
                details={"police_report_id": str(report.id)},
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        staff = await load_staff_refs(self._people, self._accounts, [principal.user_id])
        recorded_by = staff.get(principal.user_id)
        if recorded_by is None:
            raise InvalidDependencyStateError("users")
        return AdminPoliceReportDto(report, recorded_by)
