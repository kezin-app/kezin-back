from datetime import datetime, timedelta
from typing import Final

from app.modules.events.domain.entities import Event
from app.modules.events.domain.enums import EventState

ALLOWED_TRANSITIONS: Final[dict[EventState, frozenset[EventState]]] = {
    EventState.DRAFT: frozenset(
        {EventState.UNDER_REVIEW, EventState.PUBLISHED, EventState.CANCELLED}
    ),
    EventState.UNDER_REVIEW: frozenset(
        {EventState.PUBLISHED, EventState.DRAFT, EventState.CANCELLED}
    ),
    EventState.PUBLISHED: frozenset(
        {EventState.DRAFT, EventState.HIDDEN, EventState.CANCELLED, EventState.COMPLETED}
    ),
    EventState.HIDDEN: frozenset({EventState.PUBLISHED}),
    EventState.CANCELLED: frozenset(),
    EventState.COMPLETED: frozenset(),
}

COMPLETION_DELAY: Final = timedelta(hours=24)

FROZEN_STATES: Final = frozenset({EventState.DRAFT, EventState.UNDER_REVIEW, EventState.HIDDEN})


def is_transition_allowed(from_state: EventState, to_state: EventState) -> bool:
    """The state machine of events.md §3 (BRQ-04 4.6)."""
    return to_state in ALLOWED_TRANSITIONS[from_state]


def is_frozen(state: EventState, first_published_at: datetime | None) -> bool:
    """An ever-published event in `draft`, `under_review` or `hidden`: dependents keep their rows
    and stop acting (`_lifecycle.md` rule 2)."""
    return first_published_at is not None and state in FROZEN_STATES


def is_initial_state(event: Event) -> bool:
    """A row inserted in this transaction and never moved: its first state change has no
    `from_state` in the history (events.md §2 `event_state_transitions`)."""
    return (
        event.state is EventState.DRAFT
        and event.review_round == 0
        and event.first_published_at is None
    )


def is_start_due(event: Event, now: datetime) -> bool:
    """`events.emit_started` fires once for a published event whose start has come; a frozen or
    cancelled event is skipped (events.md §6.3; `_lifecycle.md` T9)."""
    return (
        event.state is EventState.PUBLISHED
        and event.started_emitted_at is None
        and event.start_at <= now
    )


def is_completion_due(event: Event, now: datetime) -> bool:
    """`events.complete_finished` completes a published event 24 hours after its end; a frozen
    event past its end stays frozen (`_lifecycle.md` T11; BRQ-04 4.6, AC13)."""
    return event.state is EventState.PUBLISHED and event.end_at + COMPLETION_DELAY <= now
