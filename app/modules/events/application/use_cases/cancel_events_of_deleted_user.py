from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.events.outbox import EventOutbox
from app.modules.events.application.dto import CancelTransition, TransitionActor
from app.modules.events.application.operations.transition_event_operation import transition_event
from app.modules.events.domain.enums import ActorKind, CancelReasonCode, EventState
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository
from app.modules.events.domain.rules.author_actions import can_cancel

_CANCELLABLE: tuple[EventState, ...] = (
    EventState.PUBLISHED,
    EventState.UNDER_REVIEW,
    EventState.DRAFT,
)


class CancelEventsOfDeletedUserUseCase:
    """The consumer of `users.user.deletion_requested`: every future event of the user that can
    be cancelled is cancelled by the system with reason `account_deleted`, not counted
    (`_lifecycle.md` T13, T8; BRQ-02 S5.1, AC8). Each event is re-read under its row lock. It
    runs on the worker's session and never commits.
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

    async def execute(self, user_id: UUID) -> int:
        """The number of events cancelled."""
        now = self._clock()
        cancelled = 0
        for event_id in await self._repository.list_organizer_event_ids(user_id, _CANCELLABLE):
            event = await self._repository.get_event(event_id, for_update=True)
            if event is None or now >= event.start_at:
                continue
            if not can_cancel(
                state=event.state,
                first_published_at=event.first_published_at,
                end_at=event.end_at,
                now=now,
            ):
                continue
            await transition_event(
                event,
                CancelTransition(CancelReasonCode.ACCOUNT_DELETED, None, counted=False),
                TransitionActor(kind=ActorKind.SYSTEM, actor_id=None),
                now=now,
                repository=self._repository,
                terms=self._terms,
                outbox=self._outbox,
                session=self._session,
            )
            cancelled += 1
        return cancelled
