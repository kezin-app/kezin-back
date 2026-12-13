from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.media import (
    MediaAlreadyClaimed,
    MediaAttachmentService,
    MediaNotFound,
    MediaNotReady,
    MediaPurpose,
    MediaPurposeMismatch,
)
from app.common.contracts.moderation_targets import ModerationTargetSnapshot
from app.common.events.outbox import EventOutbox
from app.modules.reports.domain.entities import NewCase, NewCaseSnapshot, OpenedCase
from app.modules.reports.domain.enums import (
    AppealSubjectType,
    CaseKind,
    CaseSource,
    CaseStatus,
    Category,
    TargetType,
)
from app.modules.reports.domain.events import case_created_event
from app.modules.reports.domain.exceptions import ReportEvidenceInvalidError
from app.modules.reports.domain.interfaces.repositories import (
    CaseNumberRepository,
    OpenCaseConflictError,
    ReportCaseRepository,
)
from app.modules.reports.domain.rules.deadlines import (
    appeal_target_due_at,
    due_at,
    target_due_at,
    triage_due_at,
)
from app.modules.reports.domain.rules.severity import EVENT_REVIEW_SEVERITY, default_severity

EVIDENCE_PURPOSE: MediaPurpose = "report_evidence"
OWNER_MODULE = "reports"
PLATFORM_TARGET_TITLE = "Kezin"


@dataclass(frozen=True)
class AppealLink:
    """What an appeal case appeals: exactly one of the three ids (reports.md §2.1)."""

    subject_type: AppealSubjectType
    case_id: UUID | None = None
    action_id: UUID | None = None
    automated_decision_id: UUID | None = None


@dataclass(frozen=True)
class OpenCaseCommand:
    """One new case. Story 4 opens `report` cases; the one-tap, guest, appeal, staff and review
    paths of later stories pass their own `kind` and `source` to the same operation."""

    kind: CaseKind
    source: CaseSource
    reporter_user_id: UUID | None
    reporter_email: str | None
    target_type: TargetType
    snapshot: ModerationTargetSnapshot | None
    category: Category | None  # None for an event review only
    description: str | None
    happened_offline: bool
    offline_date: date | None
    contact_allowed: bool
    is_depicted_person: bool
    evidence_media_ids: Sequence[UUID]
    appeal: AppealLink | None = None
    review_due_at: datetime | None = None
    # An `event_review` case copies the deadlines events computed (BRQ-04 S4, BRQ-13 R1).
    review_round: int | None = None
    due_at_override: datetime | None = None
    target_due_at_override: datetime | None = None
    # A guest e-mail complaint registered by staff: the legal deadline counts from its arrival.
    received_at: datetime | None = None


async def open_case(
    command: OpenCaseCommand,
    *,
    cases: ReportCaseRepository,
    numbers: CaseNumberRepository,
    media: MediaAttachmentService,
    outbox: EventOutbox,
    session: AsyncSession,
    now: datetime,
) -> OpenedCase:
    """Open a case, or return the reporter's open one on the same target (BRQ-11 A3, A9).

    Order: duplicate lookup, case number, evidence, insert, grouping, `reports.case.created`.
    It never commits; the caller owns the transaction and passes one clock reading `now`.
    """
    target_id = None if command.snapshot is None else command.snapshot.target_id
    reporter_id = command.reporter_user_id
    if command.kind is CaseKind.REPORT and reporter_id is not None and command.category is not None:
        existing = await cases.find_open_report(
            reporter_id, command.target_type, target_id, command.category
        )
        if existing is not None:
            return OpenedCase(existing, is_existing=True)

    case_id = uuid4()
    case_number = await numbers.allocate(now)
    evidence = tuple(command.evidence_media_ids)
    if evidence:
        await _attach_evidence(media, session, reporter_id, evidence, case_id)

    severity = (
        EVENT_REVIEW_SEVERITY if command.category is None else default_severity(command.category)
    )
    snapshot = command.snapshot
    new_case = NewCase(
        id=case_id,
        case_number=case_number,
        kind=command.kind,
        source=command.source,
        reporter_user_id=reporter_id,
        reporter_email=command.reporter_email,
        target_type=command.target_type,
        target_id=target_id,
        target_owner_user_id=None if snapshot is None else snapshot.owner_user_id,
        snapshot_id=None,
        category=command.category,
        severity=severity,
        description=command.description,
        happened_offline=command.happened_offline,
        offline_date=command.offline_date if command.happened_offline else None,
        contact_allowed=command.contact_allowed,
        is_depicted_person=command.is_depicted_person,
        status=CaseStatus.RECEIVED,
        due_at=command.due_at_override or due_at(command.received_at or now),
        triage_due_at=triage_due_at(now, severity),
        target_due_at=command.target_due_at_override
        or (
            appeal_target_due_at(now)
            if command.kind is CaseKind.APPEAL
            else target_due_at(now, severity)
        ),
        review_due_at=command.review_due_at,
        created_at=now,
        review_round=command.review_round,
        received_at=command.received_at,
        appeal_subject_type=None if command.appeal is None else command.appeal.subject_type,
        appeal_of_case_id=None if command.appeal is None else command.appeal.case_id,
        appeal_of_action_id=None if command.appeal is None else command.appeal.action_id,
        appeal_of_automated_decision_id=(
            None if command.appeal is None else command.appeal.automated_decision_id
        ),
    )
    new_snapshot = None
    if snapshot is not None:
        new_snapshot = NewCaseSnapshot(
            id=uuid4(),
            target_type=command.target_type,
            target_id=snapshot.target_id,
            owner_user_id=snapshot.owner_user_id,
            title=snapshot.title,
            payload=dict(snapshot.payload),
            media_ids=tuple(snapshot.media_ids),
            captured_at=now,
        )
        new_case = replace(new_case, snapshot_id=new_snapshot.id)

    try:
        record = await cases.add_case(new_case, new_snapshot, evidence)
    except OpenCaseConflictError:
        # A concurrent request of the same reporter inserted first; its case is the answer.
        existing = None
        if (
            command.kind is CaseKind.REPORT
            and reporter_id is not None
            and command.category is not None
        ):
            existing = await cases.find_open_report(
                reporter_id, command.target_type, target_id, command.category
            )
        if existing is None:
            raise
        if evidence:
            await media.release(session, evidence, OWNER_MODULE, case_id)
        return OpenedCase(existing, is_existing=True)

    if command.target_type is TargetType.INVITATION:
        # One-tap invitation reports join the sender's file, not a file of the invitation.
        await cases.group_on_sender(case_id, new_case.target_owner_user_id, new_case.due_at)
    elif target_id is not None and command.kind is not CaseKind.EVENT_REVIEW:
        await cases.group_on_target(
            case_id, command.target_type, target_id, new_case.target_owner_user_id
        )
    title = PLATFORM_TARGET_TITLE if snapshot is None else snapshot.title
    await outbox.emit(case_created_event(new_case, target_title=title))
    return OpenedCase(record, is_existing=False)


async def _attach_evidence(
    media: MediaAttachmentService,
    session: AsyncSession,
    reporter_id: UUID | None,
    evidence: tuple[UUID, ...],
    case_id: UUID,
) -> None:
    if reporter_id is None:
        raise ReportEvidenceInvalidError
    try:
        await media.attach(
            session, reporter_id, evidence, EVIDENCE_PURPOSE, OWNER_MODULE, ref_id=case_id
        )
    except (MediaNotFound, MediaNotReady, MediaPurposeMismatch, MediaAlreadyClaimed) as error:
        raise ReportEvidenceInvalidError from error
