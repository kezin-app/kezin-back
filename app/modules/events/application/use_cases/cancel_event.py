from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.events.outbox import EventOutbox
from app.modules.events.application.dto import (
    CancelTransition,
    EventCancelResult,
    EventViewReaders,
    TransitionActor,
)
from app.modules.events.application.operations.build_event_organizer_view_operation import (
    build_event_organizer_view,
)
from app.modules.events.application.operations.load_authored_event_operation import (
    load_authored_event,
)
from app.modules.events.application.operations.transition_event_operation import transition_event
from app.modules.events.domain.enums import ActorKind, CancelReasonCode
from app.modules.events.domain.exceptions import (
    EventCancelReasonRequiredError,
    EventNotCancellableError,
)
from app.modules.events.domain.interfaces.repositories import (
    EventLifecycleRepository,
    UnitOfWork,
)
from app.modules.events.domain.rules.author_actions import can_cancel
from app.modules.events.domain.rules.cancellation_counting import counts_as_cancellation


class CancelEventUseCase:
    """`events_cancel_event` (events.yaml; BRQ-04 S3, S8, R9, R15, A6, A10, AC7, AC8; BRQ-05 A7,
    A10; BRQ-12 A2; Decision Q-EVENTS-6; `_lifecycle.md` T8).

    Order: one clock reading; the `events` row lock and the author check; the state and end
    guards; the reason; the joined and confirmed counts; the transition (state and history
    row, `set_joinable(False)` returning the audience snapshot, outbox); the response view; one
    commit.
    """

    def __init__(
        self,
        repository: EventLifecycleRepository,
        readers: EventViewReaders,
        terms: ParticipationTermsService,
        outbox: EventOutbox,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._readers = readers
        self._terms = terms
        self._outbox = outbox
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self,
        organizer_id: UUID,
        event_id: UUID,
        reason_code: CancelReasonCode,
        reason_text: str | None,
        language: str,
    ) -> EventCancelResult:
        now = self._clock()
        event = await load_authored_event(event_id, organizer_id, repository=self._repository)
        if not can_cancel(
            state=event.state,
            first_published_at=event.first_published_at,
            end_at=event.end_at,
            now=now,
        ):
            raise EventNotCancellableError
        text = None if reason_text is None else reason_text.strip() or None
        if reason_code is CancelReasonCode.OTHER and text is None:
            raise EventCancelReasonRequiredError
        counts = (await self._readers.membership.get_counts([event.id])).get(event.id)
        counted = counts_as_cancellation(
            state=event.state,
            cancelled_by=ActorKind.ORGANIZER,
            joined_count=0 if counts is None else counts.going_count,
            confirmed_count=0 if counts is None else counts.confirmed_count,
            start_at=event.start_at,
            now=now,
        )
        stored = await transition_event(
            event,
            CancelTransition(reason_code, text, counted),
            TransitionActor(kind=ActorKind.ORGANIZER, actor_id=organizer_id),
            now=now,
            repository=self._repository,
            terms=self._terms,
            outbox=self._outbox,
            session=self._session,
        )
        view = await build_event_organizer_view(
            stored,
            language=language,
            now=now,
            repository=self._repository,
            readers=self._readers,
        )
        await self._unit_of_work.commit()
        return EventCancelResult(event=view, counted_in_reputation=counted)
