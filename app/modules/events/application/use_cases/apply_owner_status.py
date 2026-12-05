from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.events.outbox import EventOutbox
from app.common.localization.service import translate
from app.modules.events.application.dto import (
    OwnerStatusCommand,
    PublishTransition,
    ReturnTransition,
    TransitionActor,
)
from app.modules.events.application.operations.transition_event_operation import transition_event
from app.modules.events.domain.enums import ActorKind, EventState, PublishVia
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository
from app.modules.events.domain.rules.owner_status import (
    UNPUBLISHED_STATES,
    OwnerStatusEffect,
    owner_status_effect,
)

_SYSTEM = TransitionActor(kind=ActorKind.SYSTEM, actor_id=None)


class ApplyOwnerStatusUseCase:
    """The consumer of `users.user.status_changed` (`_lifecycle.md` T13; BRQ-13 A6, A7, A10,
    AC7; Decision Q-EVENTS-15, Q-EVENTS-16).

    Suspended or banned: every published event that has not started and every event in review
    becomes a draft flagged `unpublished_by_account_status` (`events.event.unpublished`,
    `by_account_status`). Active again after a reverted moderation: the flagged ever-published
    drafts that have not started resume (`via = reinstated`); a resume after the start is refused
    and the event stays frozen. Each event is re-read under its row lock. It runs on the worker's
    session and never commits.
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

    async def execute(self, command: OwnerStatusCommand) -> int:
        """The number of events that changed state."""
        effect = owner_status_effect(
            status=command.status, previous_status=command.previous_status, cause=command.cause
        )
        if effect is OwnerStatusEffect.UNPUBLISH:
            return await self._unpublish(command)
        if effect is OwnerStatusEffect.RESUME:
            return await self._resume(command)
        return 0

    async def _unpublish(self, command: OwnerStatusCommand) -> int:
        now = self._clock()
        changed = 0
        for event_id in await self._repository.list_organizer_event_ids(
            command.user_id, UNPUBLISHED_STATES
        ):
            event = await self._repository.get_event(event_id, for_update=True)
            if event is None or event.state not in UNPUBLISHED_STATES:
                continue
            if event.state is EventState.PUBLISHED and now >= event.start_at:
                continue
            await transition_event(
                event,
                ReturnTransition(
                    kind="unpublished",
                    reason=translate("event_unpublished_account_status"),
                    case_id=command.case_id,
                    by_account_status=True,
                ),
                _SYSTEM,
                now=now,
                repository=self._repository,
                terms=self._terms,
                outbox=self._outbox,
                session=self._session,
            )
            changed += 1
        return changed

    async def _resume(self, command: OwnerStatusCommand) -> int:
        now = self._clock()
        changed = 0
        for event_id in await self._repository.list_organizer_event_ids(
            command.user_id, (EventState.DRAFT,), account_status_drafts_only=True
        ):
            event = await self._repository.get_event(event_id, for_update=True)
            if (
                event is None
                or event.state is not EventState.DRAFT
                or not event.unpublished_by_account_status
                or event.first_published_at is None
                or now >= event.start_at
            ):
                continue
            await transition_event(
                event,
                PublishTransition(
                    PublishVia.REINSTATED, post_review_flagged=event.post_review_flagged
                ),
                _SYSTEM,
                now=now,
                repository=self._repository,
                terms=self._terms,
                outbox=self._outbox,
                session=self._session,
            )
            changed += 1
        return changed
