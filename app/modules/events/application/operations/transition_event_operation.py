from dataclasses import replace
from datetime import datetime
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.events.outbox import EventOutbox
from app.modules.events.application.dto import (
    CancelTransition,
    EventTransition,
    HideTransition,
    PublishTransition,
    ReviewTransition,
    TransitionActor,
)
from app.modules.events.domain.entities import (
    Event,
    EventCancellation,
    EventStateTransition,
    StateColumns,
)
from app.modules.events.domain.enums import EventState
from app.modules.events.domain.events import (
    event_cancelled_event,
    event_hidden_event,
    event_published_event,
    event_review_requested_event,
)
from app.modules.events.domain.exceptions import EventTransitionNotAllowedError
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository
from app.modules.events.domain.rules.lifecycle import is_initial_state, is_transition_allowed
from app.modules.events.domain.rules.review_deadlines import review_due_at, review_target_due_at


async def transition_event(
    event: Event,
    transition: EventTransition,
    actor: TransitionActor,
    *,
    now: datetime,
    repository: EventLifecycleRepository,
    terms: ParticipationTermsService,
    outbox: EventOutbox,
    session: AsyncSession,
) -> Event:
    """The one writer of `events.state` (`_lifecycle.md`; AD-16).

    `event` is the row the caller read with `get_event(for_update=True)`, so the `events` lock is
    already held; the participations rows are locked after it by `ParticipationTermsService`.
    Order: lifecycle rule, state and columns, the transition row, the participations call, the
    outbox row. Nothing commits and `now` is the caller's one clock reading.
    """
    if isinstance(transition, PublishTransition):
        return await _publish(event, transition, actor, now, repository, terms, outbox, session)
    if isinstance(transition, CancelTransition):
        return await _cancel(event, transition, actor, now, repository, terms, outbox, session)
    if isinstance(transition, HideTransition):
        return await _hide(event, transition, actor, now, repository, terms, outbox, session)
    return await _request_review(event, transition, actor, now, repository, outbox)


async def _publish(
    event: Event,
    transition: PublishTransition,
    actor: TransitionActor,
    now: datetime,
    repository: EventLifecycleRepository,
    terms: ParticipationTermsService,
    outbox: EventOutbox,
    session: AsyncSession,
) -> Event:
    _assert_allowed(event, EventState.PUBLISHED)
    is_resume = event.first_published_at is not None
    first_published_at = event.first_published_at or now
    columns: StateColumns = {
        "published_at": now,
        "first_published_at": first_published_at,
        "post_review_flagged": transition.post_review_flagged,
        "return_reason": None,
        "hidden_reason": None,
        "unpublished_by_account_status": False,
        "review_reasons": None,
    }
    await _write(event, EventState.PUBLISHED, columns, actor, now, repository)
    updated = replace(
        event,
        state=EventState.PUBLISHED,
        published_at=now,
        first_published_at=first_published_at,
        post_review_flagged=transition.post_review_flagged,
        return_reason=None,
        hidden_reason=None,
        unpublished_by_account_status=False,
        review_reasons=None,
        updated_at=now,
    )
    await terms.apply_event_terms(
        session, event.id, event.organizer_id, event.capacity, event.start_at, event.end_at, None
    )
    await terms.set_joinable(session, event.id, True, "published")
    await outbox.emit(
        event_published_event(
            updated,
            via=transition.via,
            is_resume=is_resume,
            published_at=now,
            review_round=updated.review_round,
        )
    )
    return updated


async def _request_review(
    event: Event,
    transition: ReviewTransition,
    actor: TransitionActor,
    now: datetime,
    repository: EventLifecycleRepository,
    outbox: EventOutbox,
) -> Event:
    _assert_allowed(event, EventState.UNDER_REVIEW)
    review_round = event.review_round + 1
    target_due_at = review_target_due_at(now)
    due_at = review_due_at(now)
    columns: StateColumns = {
        "review_round": review_round,
        "review_reasons": [reason.value for reason in transition.reasons],
        "always_review": transition.always_review,
        "review_requested_at": now,
        "review_target_due_at": target_due_at,
        "review_due_at": due_at,
        "post_review_flagged": False,
        "return_reason": None,
        "unpublished_by_account_status": False,
    }
    await _write(event, EventState.UNDER_REVIEW, columns, actor, now, repository)
    updated = replace(
        event,
        state=EventState.UNDER_REVIEW,
        review_round=review_round,
        review_reasons=transition.reasons,
        always_review=transition.always_review,
        review_requested_at=now,
        review_target_due_at=target_due_at,
        review_due_at=due_at,
        post_review_flagged=False,
        return_reason=None,
        unpublished_by_account_status=False,
        updated_at=now,
    )
    await outbox.emit(
        event_review_requested_event(
            updated,
            reasons=transition.reasons,
            is_resume=event.first_published_at is not None,
            requested_at=now,
            target_due_at=target_due_at,
            due_at=due_at,
            review_round=review_round,
        )
    )
    return updated


async def _hide(
    event: Event,
    transition: HideTransition,
    actor: TransitionActor,
    now: datetime,
    repository: EventLifecycleRepository,
    terms: ParticipationTermsService,
    outbox: EventOutbox,
    session: AsyncSession,
) -> Event:
    _assert_allowed(event, EventState.HIDDEN)
    columns: StateColumns = {"hidden_reason": transition.reason}
    await _write(event, EventState.HIDDEN, columns, actor, now, repository)
    updated = replace(
        event, state=EventState.HIDDEN, hidden_reason=transition.reason, updated_at=now
    )
    audience = await terms.set_joinable(session, event.id, False, "hidden")
    await outbox.emit(
        event_hidden_event(
            updated,
            reason_kind=transition.reason_kind,
            reason=transition.reason,
            case_id=transition.case_id,
            action_id=transition.action_id,
            matched_stop_word_ids=transition.matched_stop_word_ids,
            joined_user_ids=audience.joined_user_ids,
            waitlisted_user_ids=audience.waitlisted_user_ids,
            hidden_at=now,
        )
    )
    return updated


async def _cancel(
    event: Event,
    transition: CancelTransition,
    actor: TransitionActor,
    now: datetime,
    repository: EventLifecycleRepository,
    terms: ParticipationTermsService,
    outbox: EventOutbox,
    session: AsyncSession,
) -> Event:
    _assert_allowed(event, EventState.CANCELLED)
    columns: StateColumns = {
        "cancelled_at": now,
        "cancel_reason_code": transition.reason_code.value,
        "cancel_reason_text": transition.reason_text,
        "cancelled_by": actor.kind.value,
        "cancellation_counted": transition.counted,
    }
    await _write(event, EventState.CANCELLED, columns, actor, now, repository)
    updated = replace(
        event,
        state=EventState.CANCELLED,
        cancellation=EventCancellation(
            cancelled_at=now,
            reason_code=transition.reason_code,
            reason_text=transition.reason_text,
            cancelled_by=actor.kind,
            counted=transition.counted,
        ),
        updated_at=now,
    )
    audience = await terms.set_joinable(session, event.id, False, "cancelled")
    await outbox.emit(
        event_cancelled_event(
            updated,
            previous_state=event.state,
            reason_code=transition.reason_code.value,
            reason_text=transition.reason_text,
            cancelled_by=actor.kind.value,
            counted_in_reputation=transition.counted,
            joined_user_ids=audience.joined_user_ids,
            waitlisted_user_ids=audience.waitlisted_user_ids,
            cancelled_at=now,
        )
    )
    return updated


def _assert_allowed(event: Event, to_state: EventState) -> None:
    if not is_transition_allowed(event.state, to_state):
        raise EventTransitionNotAllowedError(event.state.value, to_state.value)


async def _write(
    event: Event,
    to_state: EventState,
    columns: StateColumns,
    actor: TransitionActor,
    now: datetime,
    repository: EventLifecycleRepository,
) -> None:
    await repository.write_state(event.id, to_state, columns, now)
    await repository.insert_transition(
        EventStateTransition(
            id=uuid4(),
            event_id=event.id,
            from_state=None if is_initial_state(event) else event.state,
            to_state=to_state,
            actor_kind=actor.kind,
            actor_id=actor.actor_id,
            case_id=actor.case_id,
            reason=actor.reason,
            created_at=now,
        )
    )
