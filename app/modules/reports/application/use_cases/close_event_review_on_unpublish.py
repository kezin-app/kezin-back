from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.mappers.event_review_event_mapper import EventUnpublished
from app.modules.reports.application.operations.close_case_operation import close_case
from app.modules.reports.domain.enums import CaseStatus, CloseReason
from app.modules.reports.domain.interfaces.repositories import (
    CaseClosingRepository,
    EventReviewRepository,
)

UNDER_REVIEW = "under_review"


class CloseEventReviewOnUnpublishUseCase:
    """`events.event.unpublished` with `previous_state = under_review`: the owner's account was
    suspended while the event waited for review, so its open review cases close without a
    decision (BRQ-04 S4; reports.md §6.2)."""

    def __init__(
        self,
        reviews: EventReviewRepository,
        closing: CaseClosingRepository,
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._reviews = reviews
        self._closing = closing
        self._media = media
        self._outbox = outbox
        self._session = session
        self._clock = clock

    async def execute(self, unpublished: EventUnpublished) -> int:
        if unpublished.previous_state != UNDER_REVIEW:
            return 0
        now = self._clock()
        closed = 0
        for case_id in await self._reviews.list_open_review_cases(unpublished.event_id):
            case = await self._closing.lock_case(case_id)
            if case is None or case.status is CaseStatus.CLOSED:
                continue
            await close_case(
                case,
                CloseReason.RESOLVED_AUTOMATICALLY,
                cases=self._closing,
                media=self._media,
                outbox=self._outbox,
                session=self._session,
                now=now,
            )
            closed += 1
        return closed
