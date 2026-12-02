from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.media import MediaAttachmentService
from app.common.contracts.moderation_targets import ModerationTargetSnapshot
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.operations.open_case_operation import (
    OpenCaseCommand,
    open_case,
)
from app.modules.reports.domain.enums import CaseKind, CaseSource, Category, TargetType
from app.modules.reports.domain.interfaces.repositories import (
    CaseNumberRepository,
    ReportCaseRepository,
)


class OpenEventReviewUseCase:
    """Open the `event_review` case of an event round (BRQ-04 S4, S5 steps 3-4; BRQ-13 R1, R3).

    Shared by the review request, the post-publication flag and the stop-word hide. The
    deadlines events computed are copied when given. It never commits.
    """

    def __init__(
        self,
        cases: ReportCaseRepository,
        numbers: CaseNumberRepository,
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
    ) -> None:
        self._cases = cases
        self._numbers = numbers
        self._media = media
        self._outbox = outbox
        self._session = session

    async def execute(
        self,
        *,
        event_id: UUID,
        organizer_id: UUID,
        title: str,
        review_round: int,
        reasons: tuple[str, ...],
        due_at: datetime | None,
        target_due_at: datetime | None,
        now: datetime,
    ) -> UUID:
        snapshot = ModerationTargetSnapshot(
            target_type=TargetType.EVENT.value,
            target_id=event_id,
            owner_user_id=organizer_id,
            title=title,
            payload={"title": title, "review_round": review_round, "reasons": list(reasons)},
            media_ids=(),
            is_removed=False,
        )
        opened = await open_case(
            OpenCaseCommand(
                kind=CaseKind.EVENT_REVIEW,
                source=CaseSource.SYSTEM,
                reporter_user_id=None,
                reporter_email=None,
                target_type=TargetType.EVENT,
                snapshot=snapshot,
                category=Category.R10,
                description=None,
                happened_offline=False,
                offline_date=None,
                contact_allowed=False,
                is_depicted_person=False,
                evidence_media_ids=(),
                review_round=review_round,
                due_at_override=due_at,
                target_due_at_override=target_due_at,
            ),
            cases=self._cases,
            numbers=self._numbers,
            media=self._media,
            outbox=self._outbox,
            session=self._session,
            now=now,
        )
        return opened.case.id
