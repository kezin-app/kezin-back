import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.operations.close_case_operation import close_case
from app.modules.reports.domain.enums import CloseReason
from app.modules.reports.domain.interfaces.repositories import CaseClosingRepository
from app.modules.reports.domain.rules.case_reply import is_due_to_close

logger = logging.getLogger(__name__)

BATCH_SIZE = 200


@dataclass(frozen=True)
class CloseAnsweredCasesResult:
    closed: int
    failed: int


class CloseAnsweredCasesUseCase:
    """`reports.close_answered_cases` (reports.md §7; BRQ-11 S2 step 3, 4.6, AC5).

    Closes `answered` cases whose 14-day appeal window passed without an appeal, and `decided`
    cases without a reply step (`event_review`, `staff_report`) 14 days after the decision,
    with `close_reason = appeal_window_elapsed`. Every case is re-read under its row lock at fire
    time (AD-5): a case answered again, appealed or closed since the list was read is skipped.
    One case runs in a savepoint, so a failing case rolls back alone, is logged at ERROR and is
    left for the next run. One clock reading.
    """

    def __init__(
        self,
        cases: CaseClosingRepository,
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._media = media
        self._outbox = outbox
        self._session = session
        self._clock = clock

    async def execute(self) -> CloseAnsweredCasesResult:
        now = self._clock()
        closed = failed = 0
        for case_id in await self._cases.list_due_to_close(now, BATCH_SIZE):
            try:
                async with self._session.begin_nested():
                    done = await self._close_one(case_id, now)
            except Exception:
                logger.exception("reports_case_close_failed case_id=%s", case_id)
                failed += 1
            else:
                closed += 1 if done else 0
        return CloseAnsweredCasesResult(closed=closed, failed=failed)

    async def _close_one(self, case_id: UUID, now: datetime) -> bool:
        case = await self._cases.lock_case(case_id)
        if case is None or not is_due_to_close(
            case.kind,
            case.status,
            appeal_until_at=case.appeal_until,
            decided_at=case.decided_at,
            now=now,
        ):
            return False
        await close_case(
            case,
            CloseReason.APPEAL_WINDOW_ELAPSED,
            cases=self._cases,
            media=self._media,
            outbox=self._outbox,
            session=self._session,
            now=now,
        )
        return True
