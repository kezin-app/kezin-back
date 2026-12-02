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
    NewConsentRecord,
)
from app.modules.users.domain.enums import (
    ConsentMethod,
    ConsentType,
    DeletionEventReason,
    DeletionReason,
    DeletionSource,
)
from app.modules.users.domain.events import consent_changed_event, user_deletion_requested_event
from app.modules.users.domain.exceptions import DeletionAlreadyRequestedError
from app.modules.users.domain.interfaces.repositories import (
    AccountDeletionRepository,
    ConsentRepository,
)


async def open_account_deletion(
    deletions: AccountDeletionRepository,
    consents: ConsentRepository,
    outbox: EventOutbox,
    *,
    user_id: UUID,
    source: DeletionSource,
    reason: DeletionReason,
    event_reason: DeletionEventReason,
    due_on: date,
    now: datetime,
    actor_id: UUID | None = None,
    verified_at: datetime | None = None,
    before_event: Callable[[], Awaitable[None]] | None = None,
) -> AccountDeletion:
    """Inserts the `user_deletions` row in `sign_in_blocked`, writes the deletion dates and
    emits `users.user.deletion_requested`. The caller has locked the account and checked it is
    not `deletion_requested` or `deleted`, and adds the hold last: it revokes every session,
    and the Redis tombstones of that revocation outlive a rollback. The hold's `source_ref` is
    the returned row's id.

    `before_event` runs after the dates and before the event: the user's C1 withdrawal record
    (story 3-7 order). When the user's latest C5 record is `granted`, the last write is a C5
    record `granted = false`, method `deletion`, no documents, and `users.consent.changed`
    (users.md §3, C5 `on --> off: deletion`); nothing is written otherwise.

    `actor_id` and `verified_at` are set for a staff-executed data-subject request (the staff
    member, and the time the person's code was confirmed); a user's request has neither and
    `verified_at` is `now`.

    Raises `DeletionAlreadyRequestedError` when the user already has an open request (nothing
    is written). Never commits.
    """
    deletion = await deletions.insert_deletion(
        user_id,
        NewAccountDeletion(
            source=source,
            reason=reason,
            requested_at=now,
            due_on=due_on,
            actor_id=actor_id,
            verified_at=verified_at,
        ),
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
    await _withdraw_marketing_consent(consents, outbox, user_id, now)
    return deletion


async def _withdraw_marketing_consent(
    consents: ConsentRepository, outbox: EventOutbox, user_id: UUID, now: datetime
) -> None:
    latest = (await consents.get_latest_consent_records(user_id)).get(ConsentType.C5)
    if latest is None or not latest.granted:
        return
    record = await consents.insert_consent_record(
        user_id,
        NewConsentRecord(
            consent_type=ConsentType.C5,
            granted=False,
            documents=(),
            method=ConsentMethod.DELETION,
        ),
        now,
    )
    await outbox.emit(consent_changed_event(record))
