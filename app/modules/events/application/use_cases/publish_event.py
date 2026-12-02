from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.app_config import AppConfigReader
from app.common.contracts.eligibility import OrganizerEligibilityReader
from app.common.contracts.moderation_restrictions import ModerationRestrictionReader
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.contracts.text_screening import TextScreeningService
from app.common.events.outbox import EventOutbox
from app.modules.events.application.dto import (
    EventPublishResult,
    EventViewReaders,
    TransitionActor,
)
from app.modules.events.application.operations.build_event_organizer_view_operation import (
    build_event_organizer_view,
)
from app.modules.events.application.operations.check_organizer_eligibility_operation import (
    check_organizer_eligibility,
)
from app.modules.events.application.operations.decide_event_routing_operation import (
    decide_event_routing,
    routing_transition,
)
from app.modules.events.application.operations.load_authored_event_operation import (
    load_authored_event,
)
from app.modules.events.application.operations.screen_event_text_operation import (
    screen_event_text,
)
from app.modules.events.application.operations.transition_event_operation import transition_event
from app.modules.events.domain.enums import ActorKind, EventState, PublishVia
from app.modules.events.domain.exceptions import (
    EventAlreadyStartedError,
    EventNotPublishableError,
)
from app.modules.events.domain.interfaces.repositories import (
    EventLifecycleRepository,
    UnitOfWork,
)
from app.modules.events.domain.rules.event_validation import validate_schedule


class PublishEventUseCase:
    """`events_publish_event`: the author resubmits a returned draft (events.yaml; BRQ-04 S1.4,
    S1.5, S4.2, S5, A11, R1, R10, AC9; Decisions Q-EVENTS-5, Q-EVENTS-16).

    Order: one clock reading; the `events` row lock and the author check; the draft and start
    guards; eligibility; screening of the stored texts; routing; the transition (state, history
    row, `ParticipationTermsService`, outbox); the response view; one commit. An ever-published
    draft is a resume: it is published again with `is_resume` and `via = resubmitted`, or goes
    back to review with a new `review_round`.
    """

    def __init__(
        self,
        repository: EventLifecycleRepository,
        readers: EventViewReaders,
        eligibility: OrganizerEligibilityReader,
        restrictions: ModerationRestrictionReader,
        screening: TextScreeningService,
        app_config: AppConfigReader,
        terms: ParticipationTermsService,
        outbox: EventOutbox,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._readers = readers
        self._eligibility = eligibility
        self._restrictions = restrictions
        self._screening = screening
        self._app_config = app_config
        self._terms = terms
        self._outbox = outbox
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, organizer_id: UUID, event_id: UUID, language: str
    ) -> EventPublishResult:
        now = self._clock()
        event = await load_authored_event(event_id, organizer_id, repository=self._repository)
        if event.state is not EventState.DRAFT:
            raise EventNotPublishableError
        resumed = event.first_published_at is not None
        if resumed and now >= event.start_at:
            raise EventAlreadyStartedError
        validate_schedule(event.start_at, event.end_at, now)
        await check_organizer_eligibility(
            organizer_id,
            event.type,
            eligibility=self._eligibility,
            restrictions=self._restrictions,
        )
        photos = await self._repository.list_photos(event.id)
        screened = await screen_event_text(
            title=event.title,
            description=event.description,
            photo_captions=[(photo.media_id, photo.alt_text) for photo in photos],
            screening=self._screening,
        )
        routing = await decide_event_routing(
            organizer_id=organizer_id,
            event_type=event.type,
            capacity=event.capacity,
            restriction=event.restriction,
            screening_verdict=screened.verdict,
            app_config=self._app_config,
            attendance_stats=self._readers.attendance_stats,
        )
        via = PublishVia.RESUBMITTED if resumed else PublishVia.DIRECT
        stored = await transition_event(
            event,
            routing_transition(routing, via),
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
        return EventPublishResult(
            event=view,
            outcome=stored.state,
            join_policy_adjusted=stored.join_policy_adjusted,
            warnings=view.warnings,
        )
