"""The steps every deletion start shares before its hold: the user's request (story 3-7) and
the age-check deletion (story 3-10) (users.md §2.6, §6.1)."""

from collections.abc import Awaitable, Callable
from datetime import date, datetime
from uuid import UUID

from app.common.events.outbox import EventOutbox
from app.modules.users.domain.entities import (
    AccountDeletion,
    DeletionRequested,
    NewAccountDeletion,
)
from app.modules.users.domain.enums import (
    DeletionEventReason,
    DeletionReason,
    DeletionSource,
)
from app.modules.users.domain.events import user_deletion_requested_event
from app.modules.users.domain.exceptions import DeletionAlreadyRequestedError
from app.modules.users.domain.interfaces.repositories import AccountDeletionRepository


async def open_account_deletion(
    deletions: AccountDeletionRepository,
    outbox: EventOutbox,
    *,
    user_id: UUID,
    source: DeletionSource,
    reason: DeletionReason,
    event_reason: DeletionEventReason,
    due_on: date,
    now: datetime,
    before_event: Callable[[], Awaitable[None]] | None = None,
) -> AccountDeletion:
    """Inserts the `user_deletions` row in `sign_in_blocked`, writes the deletion dates and
    emits `users.user.deletion_requested`. The caller has locked the account and checked it is
    not `deletion_requested` or `deleted`, and adds the hold last: it revokes every session,
    and the Redis tombstones of that revocation outlive a rollback. The hold's `source_ref` is
    the returned row's id.

    `before_event` runs after the dates and before the event: the user's C1 withdrawal record
    (story 3-7 order).

    Raises `DeletionAlreadyRequestedError` when the user already has an open request (nothing
    is written). Never commits.
    """
    deletion = await deletions.insert_deletion(
        user_id,
        NewAccountDeletion(source=source, reason=reason, requested_at=now, due_on=due_on),
    )
    if deletion is None:
        raise DeletionAlreadyRequestedError()
    await deletions.set_deletion_dates(user_id, requested_at=now, due_on=due_on, now=now)
    if before_event is not None:
        await before_event()
    await outbox.emit(
        user_deletion_requested_event(
            DeletionRequested(
                user_id=user_id, requested_at=now, scheduled_for=due_on, reason=event_reason
            )
        )
    )
    return deletion
