from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.mappers.event_review_event_mapper import EventPublished
from app.modules.reports.application.operations.close_case_operation import close_case
from app.modules.reports.application.use_cases.open_event_review import OpenEventReviewUseCase
from app.modules.reports.domain.enums import CaseStatus, CloseReason
from app.modules.reports.domain.interfaces.repositories import (
    CaseClosingRepository,
    CaseNumberRepository,
    EventReviewRepository,
    ReportCaseRepository,
)

AUTO_APPROVED = "auto_approved"


class ApplyEventPublishedUseCase:
    """`events.event.published` (BRQ-04 A13; BRQ-13 A1, AC4).

    `via = auto_approved`: the 24 h review window ended and events published the event, so the
    open review case of that round closes without a decision; when `post_review_flagged` the case
    stays open (or is opened) as the post-publication review item. Other `via` values are
    decisions a moderator already made through the action operation.
    """

    def __init__(
        self,
        reviews: EventReviewRepository,
        closing: CaseClosingRepository,
        cases: ReportCaseRepository,
        numbers: CaseNumberRepository,
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._reviews = reviews
        self._closing = closing
        self._cases = cases
        self._numbers = numbers
        self._media = media
        self._outbox = outbox
        self._session = session
        self._clock = clock

    async def execute(self, published: EventPublished) -> None:
        if published.via != AUTO_APPROVED:
            return
        now = self._clock()
        review = await self._reviews.find_review_case(published.event_id, published.review_round)
        if published.post_review_flagged:
            if review is None:
                await OpenEventReviewUseCase(
                    self._cases, self._numbers, self._media, self._outbox, self._session
                ).execute(
                    event_id=published.event_id,
                    organizer_id=published.organizer_id,
                    title=published.title,
                    review_round=published.review_round,
                    reasons=("post_review_flagged",),
                    due_at=None,
                    target_due_at=None,
                    now=now,
                )
            return
        if review is None or review.status is CaseStatus.CLOSED:
            return
        case = await self._closing.lock_case(review.id)
        if case is None or case.status is CaseStatus.CLOSED:
            return
        await close_case(
            case,
            CloseReason.RESOLVED_AUTOMATICALLY,
            cases=self._closing,
            media=self._media,
            outbox=self._outbox,
            session=self._session,
            now=now,
        )
