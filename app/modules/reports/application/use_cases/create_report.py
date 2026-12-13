from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.contracts.moderation_targets import ModerationTargetReader, ModerationTargetSnapshot
from app.common.events.outbox import EventOutbox
from app.common.idempotency.completion import IdempotencyCompletion
from app.common.idempotency.entities import StoredResponse
from app.modules.reports.application.dto import CreateReportCommand
from app.modules.reports.application.mappers.case_created_mapper import case_created_body
from app.modules.reports.application.operations.create_moderation_action_operation import (
    CreateActionCommand,
    create_moderation_action,
)
from app.modules.reports.application.operations.open_case_operation import (
    OpenCaseCommand,
    open_case,
)
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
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
    CaseNumberRepository,
    ModerationActionRepository,
    ReportCaseRepository,
    UnitOfWork,
)
from app.modules.reports.domain.rules.report_validation import (
    report_local_date,
    validate_new_report,
)
from app.modules.reports.domain.rules.severity import default_severity

IMAGE_RIGHTS_RULE = "R13"
IMAGE_RIGHTS_REASON = "The person shown in the image objects to its publication (rule R13)."
CREATED_STATUS = 201
EXISTING_STATUS = 200


class CreateReportUseCase:
    """`reports_create_report` (reports.yaml; BRQ-11 S1, R1-R4, A2-A7, A9, A11, A12, AC1, AC2,
    AC4; BRQ-09 A9; BRQ-01 A15).

    Order: field rules, target snapshot through the registry reader with the reporter as viewer,
    own-content refusal, then `open_case` (duplicate lookup, number, evidence, insert, grouping,
    `reports.case.created`). The 2xx response is recorded for the `Idempotency-Key` before the
    commit; a duplicate answers 200 with `is_existing`, a new case 201. One clock reading.
    """

    def __init__(
        self,
        cases: ReportCaseRepository,
        numbers: CaseNumberRepository,
        actions: ModerationActionRepository,
        target_readers: Mapping[str, ModerationTargetReader],
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._numbers = numbers
        self._actions = actions
        self._target_readers = target_readers
        self._media = media
        self._outbox = outbox
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, reporter_id: UUID, command: CreateReportCommand, completion: IdempotencyCompletion
    ) -> StoredResponse:
        now = self._clock()
        validate_new_report(
            target_type=command.target_type,
            has_target_id=command.target_id is not None,
            category=command.category,
            happened_offline=command.happened_offline,
            offline_date=command.offline_date,
            is_depicted_person=command.is_depicted_person,
            today=report_local_date(now),
        )
        snapshot = await self._snapshot(reporter_id, command)
        opened = await open_case(
            OpenCaseCommand(
                kind=CaseKind.REPORT,
                source=CaseSource.APP,
                reporter_user_id=reporter_id,
                reporter_email=None,
                target_type=command.target_type,
                snapshot=snapshot,
                category=command.category,
                description=command.description,
                happened_offline=command.happened_offline,
                offline_date=command.offline_date,
                contact_allowed=command.contact_allowed,
                is_depicted_person=command.is_depicted_person,
                evidence_media_ids=command.evidence_media_ids,
            ),
            cases=self._cases,
            numbers=self._numbers,
            media=self._media,
            outbox=self._outbox,
            session=self._session,
            now=now,
        )
        if command.is_depicted_person and not opened.is_existing and snapshot is not None:
            await self._hide_image(opened.case.id, snapshot, command.target_type, now)
        stored = await completion.record(
            EXISTING_STATUS if opened.is_existing else CREATED_STATUS, case_created_body(opened)
        )
        await self._unit_of_work.commit()
        return stored

    async def _snapshot(
        self, reporter_id: UUID, command: CreateReportCommand
    ) -> ModerationTargetSnapshot | None:
        if command.target_type is TargetType.PLATFORM or command.target_id is None:
            return None
        reader = self._target_readers[command.target_type.value]
        snapshot = await reader.snapshot(command.target_type.value, command.target_id, reporter_id)
        if snapshot is None:
            raise ReportTargetNotFoundError
        if snapshot.owner_user_id == reporter_id:
            raise CannotReportOwnContentError
        return snapshot

    async def _hide_image(
        self,
        case_id: UUID,
        snapshot: ModerationTargetSnapshot,
        target_type: TargetType,
        now: datetime,
    ) -> None:
        """An R13 objection by the depicted person hides the image at once, in the report
        transaction, by a system action (BRQ-11 S5, R8, R10, AC10). The decision is final only
        after the appeal window, by `reports.finalize_photo_decisions`."""
        hide = (
            ActionType.HIDE_CONTENT
            if target_type is TargetType.PHOTO
            else ActionType.HIDE_PROFILE_PHOTO
        )
        await self._actions.lock_image(target_type, snapshot.target_id)
        await create_moderation_action(
            CreateActionCommand(
                action_type=hide,
                actor_kind=ActorKind.SYSTEM,
                target_type=target_type,
                target_id=snapshot.target_id,
                subject_user_id=snapshot.owner_user_id,
                case_id=case_id,
                rule_code=IMAGE_RIGHTS_RULE,
                reason=IMAGE_RIGHTS_REASON,
                severity=default_severity(Category.R13),
            ),
            actions=self._actions,
            outbox=self._outbox,
            now=now,
        )
