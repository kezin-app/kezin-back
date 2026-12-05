from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.events.outbox import EventOutbox
from app.modules.events.application.dto import CompleteTransition, TransitionActor
from app.modules.events.application.operations.transition_event_operation import transition_event
from app.modules.events.domain.enums import ActorKind
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository
from app.modules.events.domain.rules.lifecycle import is_completion_due


class CompleteFinishedEventUseCase:
    """Completes one published event 24 hours after its end (`_lifecycle.md` T11; BRQ-04 4.6,
    AC13): the state, the transition row and `events.event.completed`. It re-reads the row with
    `FOR UPDATE SKIP LOCKED`; a frozen event past its end stays frozen. The job's session
    commits.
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

    async def execute(self, event_id: UUID) -> bool:
        """True when the event was completed."""
        now = self._clock()
        event = await self._repository.get_event(event_id, for_update=True, skip_locked=True)
        if event is None or not is_completion_due(event, now):
            return False
        await transition_event(
            event,
            CompleteTransition(),
            TransitionActor(kind=ActorKind.SYSTEM, actor_id=None),
            now=now,
            repository=self._repository,
            terms=self._terms,
            outbox=self._outbox,
            session=self._session,
        )
        return True
