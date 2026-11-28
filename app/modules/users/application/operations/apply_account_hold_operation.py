"""The single writer of the derived account status (AD-10; users.md §2.1a; users-design.md
§Holds and status; retro X5, X6)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.after_commit import register_authorization_version_write
from app.common.authorization.repositories import AccessStateStore
from app.common.contracts.sessions import SessionService
from app.common.events.outbox import EventOutbox
from app.modules.users.domain.entities import (
    AccountStatusChange,
    HoldRelease,
    LockedAccount,
    NewAccountHold,
)
from app.modules.users.domain.enums import StatusChangeCause, UserStatus
from app.modules.users.domain.events import user_status_changed_event
from app.modules.users.domain.exceptions import UserNotFoundError
from app.modules.users.domain.interfaces.repositories import AccountHoldRepository
from app.modules.users.domain.rules.account_status import derive_account_status


async def apply_account_hold(
    holds: AccountHoldRepository,
    outbox: EventOutbox,
    sessions: SessionService,
    access_state: AccessStateStore,
    session: AsyncSession,
    *,
    user_id: UUID,
    add: NewAccountHold | None = None,
    release: HoldRelease | None = None,
    cause: StatusChangeCause,
    now: datetime,
) -> AccountStatusChange | None:
    """Adds or releases one hold and recomputes the derived status, in the caller's transaction.

    Locks the users row first. A hold that already exists (same unique key) or a release that
    matches no releasable hold changes nothing. When the derived columns change, the
    `authorization_version` is bumped and written to Redis only after the commit. When the
    status itself changes, `users.user.status_changed` v2 is emitted, and a new
    `deletion_requested` status revokes every session through `SessionService`. Never commits.
    Returns the status change, or `None` when the status stays the same.
    """
    if (add is None) == (release is None):
        raise ValueError("apply_account_hold takes exactly one of add or release")
    account = (await holds.lock_accounts([user_id])).get(user_id)
    if account is None:
        raise UserNotFoundError()
    if add is not None and await holds.insert_hold(user_id, add, now) is None:
        return None
    if release is not None and await holds.release_hold(user_id, release, now) is None:
        return None
    return await _write_recomputed_status(
        holds, outbox, sessions, access_state, session, account=account, cause=cause, now=now
    )


async def recompute_account_status(
    holds: AccountHoldRepository,
    outbox: EventOutbox,
    sessions: SessionService,
    access_state: AccessStateStore,
    session: AsyncSession,
    *,
    user_id: UUID,
    cause: StatusChangeCause,
    now: datetime,
) -> AccountStatusChange | None:
    """Recomputes the derived status without adding or releasing a hold, in the caller's
    transaction: for a change of `deleted_at` (the erasure, users.md §2.1a).

    Locks the users row and re-reads it, then writes, bumps, emits and registers the Redis
    version write exactly as `apply_account_hold` does. Never commits. Returns the status
    change, or `None` when the status stays the same.
    """
    account = (await holds.lock_accounts([user_id])).get(user_id)
    if account is None:
        raise UserNotFoundError()
    return await _write_recomputed_status(
        holds, outbox, sessions, access_state, session, account=account, cause=cause, now=now
    )


async def _write_recomputed_status(
    holds: AccountHoldRepository,
    outbox: EventOutbox,
    sessions: SessionService,
    access_state: AccessStateStore,
    session: AsyncSession,
    *,
    account: LockedAccount,
    cause: StatusChangeCause,
    now: datetime,
) -> AccountStatusChange | None:
    user_id = account.user_id
    derived = derive_account_status(
        await holds.list_active_holds(user_id, now), account.deleted_at, now
    )
    if derived == account.derived:
        return None
    version = await holds.write_derived_status(user_id, derived, now)
    register_authorization_version_write(session, access_state, user_id, version)
    if derived.status == account.derived.status:
        return None
    change = AccountStatusChange(
        user_id=user_id,
        previous_status=account.derived.status,
        derived=derived,
        cause=cause,
        authorization_version=version,
        at=now,
    )
    await outbox.emit(user_status_changed_event(change))
    if derived.status == UserStatus.DELETION_REQUESTED:
        await sessions.revoke_all_sessions(session, user_id, "account_status")
    return change
