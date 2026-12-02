from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.media import MediaAttachmentService
from app.common.events.outbox import EventOutbox
from app.modules.reports.domain.entities import CaseStatusChange, CaseToClose
from app.modules.reports.domain.enums import AppealOutcome, CaseKind, CaseStatus, CloseReason
from app.modules.reports.domain.events import case_status_changed_event
from app.modules.reports.domain.interfaces.repositories import CaseClosingRepository
from app.modules.reports.domain.rules.retention import retention_until

MEDIA_RETENTION_REASON = "report_case_retention"
# A case a staff member opened has no reporter to tell (reports-design.md "Case rules").
_SILENT_KINDS = frozenset({CaseKind.STAFF_REPORT, CaseKind.EVENT_REVIEW})


@dataclass(frozen=True)
class ClosedCaseResult:
    case_id: UUID
    retention_until: datetime


async def close_case(
    case: CaseToClose,
    reason: CloseReason,
    *,
    appeal_outcome: AppealOutcome | None = None,
    cases: CaseClosingRepository,
    media: MediaAttachmentService,
    outbox: EventOutbox,
    session: AsyncSession,
    now: datetime,
) -> ClosedCaseResult:
    """Close a locked case (BRQ-11 R9, 4.6; reports.md §2.1, §3).

    Sets `closed_at`, `close_reason` and `retention_until` (12 months for S3-S4 or no severity,
    36 months for S1-S2 or a permanent ban, D-E10-3), writes the `closed` history row, holds the
    snapshot and evidence images until retention ends and emits `reports.case.status_changed`.
    It never commits; the caller owns the transaction and passes one clock reading `now`.
    Used by `reports.close_answered_cases` and by the appeal, review-case and reply flows of
    later stories.
    """
    until = retention_until(now, case.severity, permanent_ban=case.has_permanent_ban)
    await cases.close(case.id, reason, until, now, appeal_outcome)
    if case.retained_media_ids:
        await media.retain(session, case.retained_media_ids, until, MEDIA_RETENTION_REASON)
    await outbox.emit(
        case_status_changed_event(
            CaseStatusChange(
                case_id=case.id,
                case_number=case.case_number,
                kind=case.kind,
                reporter_user_id=case.reporter_user_id,
                reporter_email=case.reporter_email,
                previous_status=case.status,
                status=CaseStatus.CLOSED,
                outcome=case.outcome,
                appeal_outcome=appeal_outcome or case.appeal_outcome,
                appeal_until=case.appeal_until,
                notify_subject_user_id=(
                    None if case.kind in _SILENT_KINDS else case.reporter_user_id
                ),
                occurred_at=now,
            )
        )
    )
    return ClosedCaseResult(case.id, until)
