from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.outbox import EventOutbox
from app.common.idempotency.completion import IdempotencyCompletion
from app.common.idempotency.entities import StoredResponse
from app.modules.reports.application.dto import CreateAppealCommand
from app.modules.reports.application.mappers.case_created_mapper import case_created_body
from app.modules.reports.application.operations.open_case_operation import (
    AppealLink,
    OpenCaseCommand,
    open_case,
)
from app.modules.reports.domain.entities import AppealableCase, CaseStatusChange
from app.modules.reports.domain.enums import (
    AppealSubjectType,
    CaseKind,
    CaseSource,
    CaseStatus,
    Category,
    TargetType,
)
from app.modules.reports.domain.events import case_status_changed_event
from app.modules.reports.domain.exceptions import (
    ReportAppealAlreadyFiledError,
    ReportAppealSubjectNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import (
    AppealRepository,
    CaseNumberRepository,
    OpenCaseConflictError,
    ReportCaseRepository,
    UnitOfWork,
)
from app.modules.reports.domain.rules.appeals import (
    check_automated_decision_appealable,
    check_case_reply_appealable,
    check_decision_appealable,
)
from app.modules.reports.domain.rules.deadlines import (
    APPEAL_REVIEW_WORKING_DAYS,
    APPEAL_TARGET_WORKING_DAYS,
)

CREATED_STATUS = 201


class CreateAppealUseCase:
    """`reports_create_appeal` (reports.yaml; BRQ-11 S2 step 3, S4 steps 2-4, S5 step 3, R3, R7,
    R10, A10, A12, AC5, AC9, AC11; BRQ-02 S3 step 4, R5, A16; BRQ-13 S2 step 3, A4).

    Allowed in a restricted session. An appeal is a new case of category R15 with its own number
    and its own 20-day `due_at`, linked to its subject: the reply to the caller's case (the
    original becomes `appealed` and a status change is emitted), a moderation decision addressed
    to the caller, or an automated decision, which also gets `review_due_at` three working days
    on (Friday gives the next Wednesday). Each subject has one appeal; the unique indexes decide a
    race. Appeals use the `platform` target: the link to the subject is on the case. One clock
    reading.
    """

    def __init__(
        self,
        cases: ReportCaseRepository,
        numbers: CaseNumberRepository,
        appeals: AppealRepository,
        working_days: WorkingDayCalendarReader,
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._numbers = numbers
        self._appeals = appeals
        self._working_days = working_days
        self._media = media
        self._outbox = outbox
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, user_id: UUID, command: CreateAppealCommand, completion: IdempotencyCompletion
    ) -> StoredResponse:
        now = self._clock()
        link, replied, review_due_at, target_override = await self._subject(user_id, command, now)
        try:
            opened = await open_case(
                OpenCaseCommand(
                    kind=CaseKind.APPEAL,
                    source=CaseSource.APP,
                    reporter_user_id=user_id,
                    reporter_email=None,
                    target_type=TargetType.PLATFORM,
                    snapshot=None,
                    category=Category.R15,
                    description=command.description,
                    happened_offline=False,
                    offline_date=None,
                    contact_allowed=False,
                    is_depicted_person=False,
                    evidence_media_ids=command.evidence_media_ids,
                    appeal=link,
                    review_due_at=review_due_at,
                    target_due_at_override=target_override,
                ),
                cases=self._cases,
                numbers=self._numbers,
                media=self._media,
                outbox=self._outbox,
                session=self._session,
                now=now,
            )
        except OpenCaseConflictError as error:
            raise ReportAppealAlreadyFiledError from error
        if replied is not None:
            await self._mark_original_appealed(replied, now)
        stored = await completion.record(CREATED_STATUS, case_created_body(opened))
        await self._unit_of_work.commit()
        return stored

    async def _subject(
        self, user_id: UUID, command: CreateAppealCommand, now: datetime
    ) -> tuple[AppealLink, AppealableCase | None, datetime | None, datetime | None]:
        subject_id = command.subject_id
        if command.subject_type is AppealSubjectType.CASE_REPLY:
            case = await self._appeals.lock_own_case(user_id, subject_id)
            if case is None:
                raise ReportAppealSubjectNotFoundError
            check_case_reply_appealable(case, now)
            return AppealLink(command.subject_type, case_id=subject_id), case, None, None
        if command.subject_type is AppealSubjectType.MODERATION_DECISION:
            action = await self._appeals.get_own_action(user_id, subject_id)
            if action is None:
                raise ReportAppealSubjectNotFoundError
            check_decision_appealable(action, now)
            return AppealLink(command.subject_type, action_id=subject_id), None, None, None
        decision = await self._appeals.get_own_decision(user_id, subject_id)
        if decision is None:
            raise ReportAppealSubjectNotFoundError
        check_automated_decision_appealable(decision)
        review = await self._working_days.add_working_days(now, APPEAL_REVIEW_WORKING_DAYS)
        target = await self._working_days.add_working_days(now, APPEAL_TARGET_WORKING_DAYS)
        link = AppealLink(command.subject_type, automated_decision_id=subject_id)
        return link, None, review, target

    async def _mark_original_appealed(self, case: AppealableCase, now: datetime) -> None:
        await self._appeals.mark_appealed(case.id, now)
        await self._outbox.emit(
            case_status_changed_event(
                CaseStatusChange(
                    case_id=case.id,
                    case_number=case.case_number,
                    kind=case.kind,
                    reporter_user_id=case.reporter_user_id,
                    reporter_email=case.reporter_email,
                    previous_status=case.status,
                    status=CaseStatus.APPEALED,
                    outcome=case.outcome,
                    appeal_outcome=None,
                    appeal_until=case.appeal_until,
                    notify_subject_user_id=case.reporter_user_id,
                    occurred_at=now,
                )
            )
        )
