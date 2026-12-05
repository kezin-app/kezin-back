from collections.abc import Mapping
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.contracts.moderation_targets import (
    ModerationTargetReader,
    ModerationTargetSnapshot,
)
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.dto import AdminCaseRegisteredDto, RegisterAdminCaseCommand
from app.modules.reports.application.operations.open_case_operation import (
    OpenCaseCommand,
    open_case,
)
from app.modules.reports.domain.enums import CaseKind, CaseSource, TargetType
from app.modules.reports.domain.exceptions import ReportTargetNotFoundError
from app.modules.reports.domain.interfaces.repositories import (
    CaseNumberRepository,
    ReportCaseRepository,
    UnitOfWork,
)
from app.modules.reports.domain.rules.report_validation import report_local_date
from app.modules.reports.domain.rules.staff_registration import registered_received_at


class RegisterAdminCaseUseCase:
    """`admin_reports_register_case` (reports.admin.yaml; BRQ-13 4.3, §5, S1 step 1; BRQ-11 A1;
    BRQ-01 A15).

    Roles: super_admin, admin, moderator. A `guest_complaint` is an e-mail complaint typed in by
    staff: guest rules, the sender's address and a legal deadline counted from `received_at`
    (Q-ADMIN-REPORTS-1). A `staff_report` is a case staff open themselves (e.g. a suspected
    minor) so the following action has a case; app rules, no reporter, no reply (D-21). The
    snapshot is read with the guest view for a guest complaint and with the staff member as
    viewer for a staff report. Order: rules, snapshot (REPORT_TARGET_NOT_FOUND), open the case
    (number, snapshot, grouping, `reports.case.created`), audit last, commit. One clock reading.
    """

    def __init__(
        self,
        cases: ReportCaseRepository,
        numbers: CaseNumberRepository,
        target_readers: Mapping[str, ModerationTargetReader],
        media: MediaAttachmentService,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._numbers = numbers
        self._target_readers = target_readers
        self._media = media
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, command: RegisterAdminCaseCommand
    ) -> AdminCaseRegisteredDto:
        now = self._clock()
        counted_from = registered_received_at(
            kind=command.kind,
            reporter_email=command.reporter_email,
            received_at=command.received_at,
            target_type=command.target_type,
            target_id=command.target_id,
            category=command.category,
            now=now,
            today=report_local_date(now),
        )
        is_guest = command.kind is CaseKind.GUEST_COMPLAINT
        try:
            snapshot = await self._snapshot(command, None if is_guest else principal.user_id)
            opened = await open_case(
                OpenCaseCommand(
                    kind=command.kind,
                    source=CaseSource.STAFF_REGISTERED,
                    reporter_user_id=None,
                    reporter_email=command.reporter_email if is_guest else None,
                    target_type=command.target_type,
                    snapshot=snapshot,
                    category=command.category,
                    description=command.description,
                    happened_offline=False,
                    offline_date=None,
                    contact_allowed=is_guest,
                    is_depicted_person=False,
                    evidence_media_ids=(),
                    received_at=counted_from,
                ),
                cases=self._cases,
                numbers=self._numbers,
                media=self._media,
                outbox=self._outbox,
                session=self._session,
                now=now,
            )
            case = opened.case
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="reports.case.register",
                module="reports",
                object_type="report_case",
                object_id=case.id,
                case_id=case.id,
                details={
                    "kind": command.kind.value,
                    "target_type": command.target_type.value,
                    "category": command.category.value,
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return AdminCaseRegisteredDto(case.id, case.case_number, case.due_at)

    async def _snapshot(
        self, command: RegisterAdminCaseCommand, viewer_id: UUID | None
    ) -> ModerationTargetSnapshot | None:
        if command.target_type is TargetType.PLATFORM or command.target_id is None:
            return None
        reader = self._target_readers[command.target_type.value]
        snapshot = await reader.snapshot(
            command.target_type.value,
            command.target_id,
            viewer_id,
        )
        if snapshot is None:
            raise ReportTargetNotFoundError
        return snapshot
