from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.mappers.event_review_event_mapper import EventHidden
from app.modules.reports.application.operations.record_automated_decision_operation import (
    record_automated_decision,
)
from app.modules.reports.application.use_cases.open_event_review import OpenEventReviewUseCase
from app.modules.reports.domain.entities import NewCaseSnapshot
from app.modules.reports.domain.enums import AutomatedDecisionType, TargetType
from app.modules.reports.domain.interfaces.repositories import (
    AutomatedDecisionRepository,
    CaseNumberRepository,
    EventReviewRepository,
    ReportCaseRepository,
)
from app.modules.reports.domain.rules.automated_decisions import new_decision
from app.modules.reports.domain.rules.deadlines import EVENT_AUTO_HIDE_REVIEW_TARGET

STOP_WORD_MATCH = "stop_word_match"
EVENTS_MODULE = "events"


class RecordEventAutoHideUseCase:
    """`events.event.hidden` with `reason_kind = stop_word_match` (BRQ-04 A16; BRQ-11 R7).

    Events already hid the event, so reports emits no hide: it records the `event_auto_hide`
    automated decision with a snapshot of the event (the organizer can object, S4) and opens an
    `event_review` case in the next review round so a moderator decides. The decision is unique
    per event; a repeated event finds it and opens nothing. Other hide reasons are ignored.
    """

    def __init__(
        self,
        reviews: EventReviewRepository,
        decisions: AutomatedDecisionRepository,
        cases: ReportCaseRepository,
        numbers: CaseNumberRepository,
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._reviews = reviews
        self._decisions = decisions
        self._cases = cases
        self._numbers = numbers
        self._media = media
        self._outbox = outbox
        self._session = session
        self._clock = clock

    async def execute(self, hidden: EventHidden, title: str) -> None:
        if hidden.reason_kind != STOP_WORD_MATCH:
            return
        now = self._clock()
        snapshot = NewCaseSnapshot(
            id=uuid4(),
            target_type=TargetType.EVENT,
            target_id=hidden.event_id,
            owner_user_id=hidden.organizer_id,
            title=title,
            payload={
                "title": title,
                "matched_stop_word_ids": [str(i) for i in hidden.matched_stop_word_ids],
            },
            media_ids=(),
            captured_at=now,
        )
        await self._reviews.add_snapshot(snapshot)
        decision = new_decision(
            decision_id=uuid4(),
            user_id=hidden.organizer_id,
            decision_type=AutomatedDecisionType.EVENT_AUTO_HIDE,
            source_module=EVENTS_MODULE,
            subject_type="event",
            subject_id=hidden.event_id,
            metric_name=STOP_WORD_MATCH,
            metric_value=max(len(hidden.matched_stop_word_ids), 1),
            threshold=1,
            unit="count",
            applied_at=hidden.hidden_at,
            now=now,
            subject_snapshot_id=snapshot.id,
        )
        _, created = await record_automated_decision(
            decision, decisions=self._decisions, outbox=self._outbox
        )
        if not created:
            return
        await OpenEventReviewUseCase(
            self._cases, self._numbers, self._media, self._outbox, self._session
        ).execute(
            event_id=hidden.event_id,
            organizer_id=hidden.organizer_id,
            title=title,
            review_round=await self._reviews.next_review_round(hidden.event_id),
            reasons=("stop_word_match",),
            due_at=None,
            target_due_at=now + EVENT_AUTO_HIDE_REVIEW_TARGET,
            now=now,
        )
