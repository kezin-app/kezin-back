from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from app.common.events.outbox import EventOutbox
from app.modules.auth.domain.events import session_revoked_event
from app.modules.auth.domain.interfaces.repositories import AuthRepository


async def revoke_account_sessions(
    repository: AuthRepository,
    outbox: EventOutbox,
    *,
    user_id: UUID,
    session_ids: Sequence[UUID],
    reason: str,
    revoked_by_session_id: UUID | None,
    at: datetime,
) -> list[UUID]:
    """Revoke sessions of one user that are still active and emit `auth.session.revoked` for
    each, in ascending id order, in the caller's transaction. Returns the revoked ids."""
    revoked = await repository.revoke_sessions(
        sorted(session_ids),
        revoked_at=at,
        reason=reason,
        revoked_by_session_id=revoked_by_session_id,
    )
    for session_id in revoked:
        await outbox.emit(
            session_revoked_event(
                user_id=user_id,
                session_id=session_id,
                reason=reason,
                revoked_by_session_id=revoked_by_session_id,
                at=at,
            )
        )
    return revoked
