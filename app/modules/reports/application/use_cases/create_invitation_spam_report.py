from collections.abc import Mapping
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.contracts.moderation_targets import ModerationTargetReader
from app.common.events.outbox import EventOutbox
from app.common.idempotency.completion import IdempotencyCompletion
from app.common.idempotency.entities import StoredResponse
from app.modules.reports.application.mappers.case_created_mapper import case_created_body
from app.modules.reports.application.operations.open_case_operation import (
    OpenCaseCommand,
    open_case,
)
from app.modules.reports.application.operations.record_automated_decision_operation import (
    record_automated_decision,
)
from app.modules.reports.domain.enums import (
    AutomatedDecisionType,
    CaseKind,
    CaseSource,
    Category,
    TargetType,
)
from app.modules.reports.domain.exceptions import (
    CannotReportOwnContentError,
    ReportTargetNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import (
    AutomatedDecisionRepository,
    CaseNumberRepository,
    ReportCaseRepository,
    UnitOfWork,
)
from app.modules.reports.domain.rules.automated_decisions import (
    INVITATION_SPAM_THRESHOLD,
    INVITATION_SPAM_WINDOW,
    new_decision,
)

CREATED_STATUS = 201
EXISTING_STATUS = 200
COOLDOWN_METRIC = "invitation_spam_reports_30d"


class CreateInvitationSpamReportUseCase:
    """`reports_create_invitation_spam_report` (reports.yaml; BRQ-11 A13, R2, R7, AC13; BRQ-07 S4
    step 4, A6, R5, R10, AC8, AC12; BRQ-10 R7; BRQ-13 S9, A24, A25).

    One tap, no form: a case on the invitation, category R11, no description, joined to the
    sender's open invitation-report file (`open_case` does the grouping). The sender is told
    nothing: the payload of `reports.case.created` names no notification for them. The third R11
    case against one sender in 30 days applies the 30-day invitation cooldown as an automated
    decision in the same transaction (a repeated report on one invitation is the existing case and
    counts once). The invitee reporting three invitations counts three times (Q-REPORTS-4). One
    clock reading.
    """

    def __init__(
        self,
        cases: ReportCaseRepository,
        numbers: CaseNumberRepository,
        decisions: AutomatedDecisionRepository,
        target_readers: Mapping[str, ModerationTargetReader],
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._numbers = numbers
        self._decisions = decisions
        self._target_readers = target_readers
        self._media = media
        self._outbox = outbox
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, reporter_id: UUID, invitation_id: UUID, completion: IdempotencyCompletion
    ) -> StoredResponse:
        now = self._clock()
        reader = self._target_readers[TargetType.INVITATION.value]
        snapshot = await reader.snapshot(TargetType.INVITATION.value, invitation_id, reporter_id)
        if snapshot is None:
            raise ReportTargetNotFoundError
        if snapshot.owner_user_id == reporter_id:
            raise CannotReportOwnContentError
        opened = await open_case(
            OpenCaseCommand(
                kind=CaseKind.REPORT,
                source=CaseSource.APP,
                reporter_user_id=reporter_id,
                reporter_email=None,
                target_type=TargetType.INVITATION,
                snapshot=snapshot,
                category=Category.R11,
                description=None,
                happened_offline=False,
                offline_date=None,
                contact_allowed=False,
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
        if not opened.is_existing and snapshot.owner_user_id is not None:
            await self._apply_cooldown(snapshot.owner_user_id, now)
        stored = await completion.record(
            EXISTING_STATUS if opened.is_existing else CREATED_STATUS, case_created_body(opened)
        )
        await self._unit_of_work.commit()
        return stored

    async def _apply_cooldown(self, sender_id: UUID, now: datetime) -> None:
        count = await self._cases.count_invitation_spam(sender_id, now - INVITATION_SPAM_WINDOW)
        if count < INVITATION_SPAM_THRESHOLD:
            return
        decision = new_decision(
            decision_id=uuid4(),
            user_id=sender_id,
            decision_type=AutomatedDecisionType.INVITATION_COOLDOWN,
            source_module="reports",
            subject_type=None,
            subject_id=None,
            metric_name=COOLDOWN_METRIC,
            metric_value=count,
            threshold=INVITATION_SPAM_THRESHOLD,
            unit="count",
            applied_at=now,
            now=now,
        )
        await record_automated_decision(decision, decisions=self._decisions, outbox=self._outbox)
