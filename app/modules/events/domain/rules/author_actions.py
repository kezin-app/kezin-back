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
    """The rows of «Действия» in display order (BRQ-04 S8, R15, A22).

    Edit is offered in an editable state before the start (Decision Q-EVENTS-7); the private link
    only for an own Private Event that is live and has not started; cancel from review,
    published, or an ever-published draft until the end; duplicate is always offered.
    """
    actions: list[AuthorAction] = []
    if state in EDITABLE_STATES and now < start_at:
        actions.append(AuthorAction.EDIT)
    actions.append(AuthorAction.DUPLICATE)
    if event_type is EventType.PRIVATE and state in CANCELLABLE_STATES and now < start_at:
        actions.append(AuthorAction.INVITE_LINK)
    if can_cancel(state=state, first_published_at=first_published_at, end_at=end_at, now=now):
        actions.append(AuthorAction.CANCEL)
    return tuple(actions)
