from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.mappers.event_review_event_mapper import ReviewRequested
from app.modules.reports.application.use_cases.open_event_review import OpenEventReviewUseCase
from app.modules.reports.domain.interfaces.repositories import (
    CaseNumberRepository,
    EventReviewRepository,
    ReportCaseRepository,
)


class OpenEventReviewCaseUseCase:
    """`events.event.review_requested` -> one `event_review` case per (event, review round)
    with the deadlines events computed (BRQ-04 S4, S5 steps 3-4; BRQ-13 R1, R3). A redelivery or
    a repeated request for the round finds the case and does nothing."""

    def __init__(
        self,
        reviews: EventReviewRepository,
        cases: ReportCaseRepository,
        numbers: CaseNumberRepository,
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._reviews = reviews
        self._cases = cases
        self._numbers = numbers
        self._media = media
        self._outbox = outbox
        self._session = session
        self._clock = clock

    async def execute(self, request: ReviewRequested) -> UUID | None:
        if await self._reviews.find_review_case(request.event_id, request.review_round):
            return None
        return await OpenEventReviewUseCase(
            self._cases, self._numbers, self._media, self._outbox, self._session
        ).execute(
            event_id=request.event_id,
            organizer_id=request.organizer_id,
            title=request.title,
            review_round=request.review_round,
            reasons=request.reasons,
            due_at=request.due_at,
            target_due_at=request.target_due_at,
            now=self._clock(),
        )
