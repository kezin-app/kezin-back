from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.events.outbox import EventOutbox
from app.modules.events.application.dto import PublishTransition, TransitionActor
from app.modules.events.application.operations.transition_event_operation import transition_event
from app.modules.events.domain.enums import ActorKind, EventState, PublishVia
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository


class AutoApproveEventReviewUseCase:
    """Publishes an event whose review was not decided within 24 hours (BRQ-04 A13, R10; the
    review is post-published and flagged for a later look). It re-reads the event under its row
    lock and acts only when the same review round is still open, so it is idempotent on (event,
    review_round) and a moderator's approval that won the race leaves it a no-op. An
    `always_review` event and an event whose start has passed are never auto-approved.
    """

    def __init__(
        self,
        repository: EventLifecycleRepository,
        terms: ParticipationTermsService,
        outbox: EventOutbox,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._terms = terms
        self._outbox = outbox
        self._session = session
        self._clock = clock

    async def execute(self, event_id: UUID, review_round: int) -> bool:
        """True when the event was published."""
        now = self._clock()
        event = await self._repository.get_event(event_id, for_update=True)
        if (
            event is None
            or event.state is not EventState.UNDER_REVIEW
            or event.review_round != review_round
            or event.always_review
            or event.review_due_at is None
            or event.review_due_at > now
            or now >= event.start_at
        ):
            return False
        await transition_event(
            event,
            PublishTransition(PublishVia.AUTO_APPROVED, post_review_flagged=True),
            TransitionActor(kind=ActorKind.SYSTEM, actor_id=None),
            now=now,
            repository=self._repository,
            terms=self._terms,
            outbox=self._outbox,
            session=self._session,
        )
        return True
