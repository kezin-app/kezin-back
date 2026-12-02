from collections.abc import Mapping

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.contracts.moderation_targets import ModerationTargetReader
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.dto import CreateGuestComplaintCommand, GuestComplaintAckDto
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
from app.modules.reports.domain.rules.report_validation import (
    report_local_date,
    validate_guest_complaint,
)


class CreateGuestComplaintUseCase:
    """`reports_create_guest_complaint` (reports.yaml; BRQ-11 4.2 Guest, A1, R2, R3, AC3; BRQ-01
    A6, R3; BRQ-13 4.3).

    No sign-in. A guest may complain about a Published Public Event or about Kezin itself: the
    event snapshot is read with no viewer, so anything a guest cannot see is a missing target. The
    e-mail is the reply address, stored on the case only and never logged (D-E10-7). A guest case
    has no reporter account, so there is no duplicate lookup and no evidence. The route is rate
    limited by the common guest limit. One clock reading.
    """

    def __init__(
        self,
        cases: ReportCaseRepository,
        numbers: CaseNumberRepository,
        target_readers: Mapping[str, ModerationTargetReader],
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._numbers = numbers
        self._target_readers = target_readers
        self._media = media
        self._outbox = outbox
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, command: CreateGuestComplaintCommand) -> GuestComplaintAckDto:
        now = self._clock()
        validate_guest_complaint(
            target_type=command.target_type,
            has_event_id=command.event_id is not None,
            category=command.category,
            happened_offline=command.happened_offline,
            offline_date=command.offline_date,
            today=report_local_date(now),
        )
        snapshot = None
        if command.target_type is TargetType.EVENT and command.event_id is not None:
            reader = self._target_readers[TargetType.EVENT.value]
            snapshot = await reader.snapshot(TargetType.EVENT.value, command.event_id, None)
            if snapshot is None:
                raise ReportTargetNotFoundError
        opened = await open_case(
            OpenCaseCommand(
                kind=CaseKind.GUEST_COMPLAINT,
                source=CaseSource.WEB_FORM,
                reporter_user_id=None,
                reporter_email=command.email,
                target_type=command.target_type,
                snapshot=snapshot,
                category=command.category,
                description=command.description,
                happened_offline=command.happened_offline,
                offline_date=command.offline_date,
                contact_allowed=True,
                is_depicted_person=False,
                evidence_media_ids=(),
            ),
            cases=self._cases,
            numbers=self._numbers,
            media=self._media,
            outbox=self._outbox,
            session=self._session,
            now=now,
        )
        await self._unit_of_work.commit()
        case = opened.case
        return GuestComplaintAckDto(case.case_number, case.created_at, case.due_at)
