from datetime import datetime

from app.modules.events.domain.enums import AuthorAction, EventState, EventType

EDITABLE_STATES = frozenset({EventState.DRAFT, EventState.UNDER_REVIEW, EventState.PUBLISHED})
CANCELLABLE_STATES = frozenset({EventState.UNDER_REVIEW, EventState.PUBLISHED})


def can_cancel(
    *, state: EventState, first_published_at: datetime | None, end_at: datetime, now: datetime
) -> bool:
    """Cancel is offered from review, published, or an ever-published draft, until the end
    (BRQ-04 S3, S8; Decision Q-EVENTS-6)."""
    is_returned_after_publication = state is EventState.DRAFT and first_published_at is not None
    return (state in CANCELLABLE_STATES or is_returned_after_publication) and now < end_at


def available_author_actions(
    *,
    event_type: EventType,
    state: EventState,
    first_published_at: datetime | None,
    start_at: datetime,
    end_at: datetime,
    now: datetime,
) -> tuple[AuthorAction, ...]:
    """The rows of «Действия» in display order; «Отменить встречу» is always last (BRQ-04 S8,
    R15, A22). Derived from state, authorship, type and time, never stored."""
    actions: list[AuthorAction] = []
    if state in EDITABLE_STATES and now < start_at:
        actions.append(AuthorAction.EDIT)
    if state is not EventState.HIDDEN:
        actions.append(AuthorAction.DUPLICATE)
    if event_type is EventType.PRIVATE and state is EventState.PUBLISHED and now < start_at:
        actions.append(AuthorAction.INVITE_LINK)
    if can_cancel(state=state, first_published_at=first_published_at, end_at=end_at, now=now):
        actions.append(AuthorAction.CANCEL)
    return tuple(actions)


def cancellation_would_count(
    *, state: EventState, joined_count: int, confirmed_count: int, start_at: datetime, now: datetime
) -> bool:
    """Whether cancelling now counts in the 90-day figure: not for zero joined participants, not
    for an event under review, and not when nobody confirmed at the start (BRQ-04 R9, A6, A10)."""
    if state is EventState.UNDER_REVIEW or joined_count == 0:
        return False
    return not (now >= start_at and confirmed_count == 0)
