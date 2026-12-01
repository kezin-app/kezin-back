from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.app_config import AppConfigReader
from app.common.contracts.eligibility import OrganizerEligibilityReader
from app.common.contracts.media import MediaAttachmentService
from app.common.contracts.moderation_restrictions import ModerationRestrictionReader
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.contracts.text_screening import TextScreeningService
from app.common.events.outbox import EventOutbox
from app.modules.events.application.dto import (
    CreateEventCommand,
    EventPublishResult,
    EventViewReaders,
    PublishTransition,
    ReviewTransition,
    TransitionActor,
)
from app.modules.events.application.mappers.event_mapper import build_event
from app.modules.events.application.operations.attach_event_photos_operation import (
    attach_event_photos,
)
from app.modules.events.application.operations.build_event_organizer_view_operation import (
    build_event_organizer_view,
)
from app.modules.events.application.operations.check_organizer_eligibility_operation import (
    check_organizer_eligibility,
)
from app.modules.events.application.operations.decide_event_routing_operation import (
    decide_event_routing,
)
from app.modules.events.application.operations.resolve_event_location_operation import (
    resolve_event_location,
)
from app.modules.events.application.operations.screen_event_text_operation import (
    screen_event_text,
)
from app.modules.events.application.operations.transition_event_operation import transition_event
from app.modules.events.domain.entities import Event
from app.modules.events.domain.enums import ActorKind, EventState, PublishVia
from app.modules.events.domain.exceptions import EventTransitionNotAllowedError
from app.modules.events.domain.interfaces.repositories import (
    EventLifecycleRepository,
    UnitOfWork,
)
from app.modules.events.domain.rules.event_validation import (
    adjust_join_policy,
    validate_cost,
    validate_photo_inputs,
    validate_restriction,
    validate_schedule,
)


class CreateEventUseCase:
    """`events_create_event` (events.yaml; BRQ-04 S1, S4.1, S5, R1-R7, R10, R11, A2-A5, A12, A14,
    A17, A19, A23, A24, AC1-AC4, AC9-AC11, AC15-AC17; BRQ-14 S3.2, A5, AC9).

    Order: one clock reading; replay of the same `client_draft_id`; eligibility and restriction;
    field rules; references and location; screening; routing; insert of the event (no lock is
    taken before it: the unique key decides a race); photo attach; the `events` row lock; the
    transition (state, history row, `ParticipationTermsService`, outbox); the response view; one
    commit.
    """

    def __init__(
        self,
        repository: EventLifecycleRepository,
        readers: EventViewReaders,
        eligibility: OrganizerEligibilityReader,
        restrictions: ModerationRestrictionReader,
        screening: TextScreeningService,
        app_config: AppConfigReader,
        media: MediaAttachmentService,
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
        self._media = media
        self._terms = terms
        self._outbox = outbox
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, organizer_id: UUID, command: CreateEventCommand, language: str
    ) -> EventPublishResult:
        now = self._clock()
        replayed = await self._repository.get_event_by_client_draft_id(
            organizer_id, command.client_draft_id
        )
        if replayed is not None:
            return await self._result(replayed, language, now)
        await check_organizer_eligibility(
            organizer_id,
            command.type,
            eligibility=self._eligibility,
            restrictions=self._restrictions,
        )
        validate_schedule(command.start_at, command.end_at, now)
        validate_restriction(command.restriction)
        validate_cost(None if command.attributes is None else command.attributes.cost)
        validate_photo_inputs(
            [photo.alt_text for photo in command.photos],
            [photo.media_id for photo in command.photos],
        )
        location = await resolve_event_location(
            category_id=command.category_id,
            city_id=command.city_id,
            location=command.location,
            language=language,
            catalogs=self._readers.catalogs,
            places=self._readers.places,
        )
        verdict = await screen_event_text(
            title=command.title,
            description=command.description,
            photo_captions=[(photo.media_id, photo.alt_text) for photo in command.photos],
            screening=self._screening,
        )
        routing = await decide_event_routing(
            organizer_id=organizer_id,
            event_type=command.type,
            capacity=command.capacity,
            restriction=command.restriction,
            screening_verdict=verdict,
            app_config=self._app_config,
            attendance_stats=self._readers.attendance_stats,
        )
        join_policy = adjust_join_policy(command.type, command.capacity, command.join_policy)
        event = build_event(
            event_id=uuid4(),
            organizer_id=organizer_id,
            command=command,
            join_policy=join_policy.join_policy,
            join_policy_adjusted=join_policy.adjusted,
            address=location.address,
            point=location.point,
            place_id=location.place_id,
            district_id=location.district_id,
            now=now,
        )
        if not await self._repository.insert_event(event):
            replayed = await self._repository.get_event_by_client_draft_id(
                organizer_id, command.client_draft_id
            )
            if replayed is None:
                raise EventTransitionNotAllowedError(EventState.DRAFT.value, EventState.DRAFT.value)
            return await self._result(replayed, language, now)
        await attach_event_photos(
            event.id,
            organizer_id,
            command.photos,
            media=self._media,
            repository=self._repository,
            session=self._session,
        )
        locked = await self._repository.get_event(event.id, for_update=True)
        if locked is None:
            raise EventTransitionNotAllowedError(EventState.DRAFT.value, routing.target_state.value)
        transition = (
            PublishTransition(PublishVia.DIRECT, routing.post_review_flagged)
            if routing.target_state is EventState.PUBLISHED
            else ReviewTransition(routing.reasons, routing.always_review)
        )
        stored = await transition_event(
            locked,
            transition,
            TransitionActor(kind=ActorKind.ORGANIZER, actor_id=organizer_id),
            now=now,
            repository=self._repository,
            terms=self._terms,
            outbox=self._outbox,
            session=self._session,
        )
        result = await self._result(stored, language, now)
        await self._unit_of_work.commit()
        return result

    async def _result(self, event: Event, language: str, now: datetime) -> EventPublishResult:
        view = await build_event_organizer_view(
            event,
            language=language,
            now=now,
            repository=self._repository,
            readers=self._readers,
        )
        return EventPublishResult(
            event=view,
            outcome=event.state,
            join_policy_adjusted=event.join_policy_adjusted,
            warnings=view.warnings,
        )
