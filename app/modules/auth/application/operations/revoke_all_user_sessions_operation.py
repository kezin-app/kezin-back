from datetime import datetime
from uuid import UUID

from app.common.authorization.repositories import AccessStateStore
from app.common.events.outbox import EventOutbox
from app.modules.auth.domain.events import session_revoked_event
from app.modules.auth.domain.interfaces.repositories import AuthRepository


async def revoke_all_user_sessions(
    repository: AuthRepository,
    outbox: EventOutbox,
    access_state: AccessStateStore,
    *,
    user_id: UUID,
    reason: str,
    at: datetime,
) -> int:
    """Lock the user's sessions that are not revoked (ascending id), revoke them with `reason`,
    emit `auth.session.revoked` for each and write a revocation tombstone for each right away, so
    no request can cache one as active again. If the caller then rolls back, the sessions answer
    SESSION_REVOKED until the tombstone expires (fail closed). Returns how many were revoked."""
    session_ids = await repository.lock_active_session_ids(user_id)
    revoked = await repository.revoke_sessions(
        session_ids, revoked_at=at, reason=reason, revoked_by_session_id=None
    )
    for session_id in revoked:
        await outbox.emit(
            session_revoked_event(
                user_id=user_id,
                session_id=session_id,
                reason=reason,
                revoked_by_session_id=None,
                at=at,
            )
        )
    await access_state.mark_sessions_revoked(revoked)
    return len(revoked)
