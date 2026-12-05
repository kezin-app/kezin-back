from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.events.outbox import EventOutbox
from app.modules.events.application.dto import (
    CancelTransition,
    EventTransition,
    HideTransition,
    ModerationActionCommand,
    PublishTransition,
    ReturnTransition,
    TransitionActor,
)
from app.modules.events.application.mappers.moderation_event_mapper import moderation_reason
from app.modules.events.application.operations.transition_event_operation import transition_event
from app.modules.events.domain.entities import Event
from app.modules.events.domain.enums import (
    ActorKind,
    CancelReasonCode,
    PublishVia,
)
from app.modules.events.domain.events import moderation_action_rejected_event
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository
from app.modules.events.domain.rules.moderation_actions import (
    ModerationActionType,
    RejectionReason,
    check_moderation_action,
    moderation_action_type,
)


class ApplyModerationActionUseCase:
    """The consumer of `reports.moderation_action.applied` on an event (events.md §6.2; BRQ-04
    S4, S5.5, A11, A13, A15, R10, AC9, AC10, AC12; BRQ-13 A1, A6, A10, R3, R4; `_lifecycle.md`
    T3, T5-T8, T14).

    Order: the `events` row lock; the state and review-round check; the transition (state and
    history row, `ParticipationTermsService`, outbox). An action that no longer fits emits
    `events.moderation_action.rejected` and changes nothing. It runs on the worker's session and
    never commits.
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

    async def execute(self, command: ModerationActionCommand) -> bool:
        """True when the action was applied."""
        action = moderation_action_type(command.action_type)
        event = await self._repository.get_event(command.event_id, for_update=True)
        if action is None or event is None:
            return False
        now = self._clock()
        rejection = check_moderation_action(
            action,
            state=event.state,
            first_published_at=event.first_published_at,
            review_round=event.review_round,
            expected_state=command.expected_target_state,
            expected_round=command.review_round,
        )
        if rejection is None and _starts_before(event, action, now):
            rejection = RejectionReason.STATE_CHANGED
        if rejection is not None:
            await self._reject(event, command, rejection, now)
            return False
        actor = TransitionActor(
            kind=ActorKind.SYSTEM if command.actor_kind == "system" else ActorKind.MODERATOR,
            actor_id=None,
            case_id=command.case_id,
            reason=moderation_reason(command.rule_code),
        )
        await transition_event(
            event,
            _transition(action, command),
            actor,
            now=now,
            repository=self._repository,
            terms=self._terms,
            outbox=self._outbox,
            session=self._session,
        )
        return True

    async def _reject(
        self,
        event: Event,
        command: ModerationActionCommand,
        reason: RejectionReason,
        now: datetime,
    ) -> None:
        await self._outbox.emit(
            moderation_action_rejected_event(
                event,
                action_id=command.action_id,
                action_type=command.action_type,
                expected_state=command.expected_target_state,
                reason=reason.value,
                rejected_at=now,
            )
        )


def _starts_before(event: Event, action: ModerationActionType, now: datetime) -> bool:
    """An approval never publishes an event whose start has passed (Decision Q-EVENTS-16)."""
    return action is ModerationActionType.APPROVE_EVENT and now >= event.start_at


def _transition(action: ModerationActionType, command: ModerationActionCommand) -> EventTransition:
    reason = moderation_reason(command.rule_code)
    match action:
        case ModerationActionType.APPROVE_EVENT:
            return PublishTransition(PublishVia.REVIEW_APPROVED, post_review_flagged=False)
        case ModerationActionType.DECLINE_EVENT:
            return ReturnTransition(
                "declined",
                reason,
                rule_code=command.rule_code,
                case_id=command.case_id,
                action_id=command.action_id,
            )
        case ModerationActionType.UNPUBLISH_EVENT:
            return ReturnTransition(
                "unpublished",
                reason,
                rule_code=command.rule_code,
                case_id=command.case_id,
                action_id=command.action_id,
            )
        case ModerationActionType.CANCEL_EVENT:
            return CancelTransition(CancelReasonCode.MODERATOR_DECISION, None, counted=False)
        case ModerationActionType.HIDE_CONTENT | ModerationActionType.REMOVE_CONTENT:
            removed = action is ModerationActionType.REMOVE_CONTENT
            return HideTransition(
                "removed" if removed else "moderator",
                reason,
                case_id=command.case_id,
                action_id=command.action_id,
                removed=removed,
            )
