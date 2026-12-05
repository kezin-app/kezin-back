from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.events.outbox import EventOutbox
from app.modules.events.application.dto import (
    ModerationRevertCommand,
    PublishTransition,
    TransitionActor,
)
from app.modules.events.application.operations.transition_event_operation import transition_event
from app.modules.events.domain.enums import ActorKind, PublishVia
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository
from app.modules.events.domain.rules.moderation_actions import can_revert, moderation_action_type


class RevertModerationActionUseCase:
    """The consumer of `reports.moderation_action.reverted` on an event: a hidden, removed or
    unpublished event resumes (`events.event.published` via `restored`, `_lifecycle.md` T7;
    BRQ-13 A10). A cancelled event, an event that started and an event already live are left as
    they are. It runs on the worker's session and never commits.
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

    async def execute(self, command: ModerationRevertCommand) -> bool:
        """True when the event resumed."""
        reverted = moderation_action_type(command.reverted_action_type)
        event = await self._repository.get_event(command.event_id, for_update=True)
        if reverted is None or event is None:
            return False
        now = self._clock()
        if now >= event.start_at or not can_revert(
            reverted,
            state=event.state,
            first_published_at=event.first_published_at,
            unpublished_by_account_status=event.unpublished_by_account_status,
        ):
            return False
        await transition_event(
            event,
            PublishTransition(PublishVia.RESTORED, post_review_flagged=event.post_review_flagged),
            TransitionActor(kind=ActorKind.MODERATOR, actor_id=None),
            now=now,
            repository=self._repository,
            terms=self._terms,
            outbox=self._outbox,
            session=self._session,
        )
        return True
