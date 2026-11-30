import logging
from datetime import datetime

from app.common.authorization.repositories import AccessStateStore
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.auth.domain.enums import RevokeReason, SessionKind
from app.modules.auth.domain.events import session_revoked_event
from app.modules.auth.domain.exceptions import SessionRevokedError
from app.modules.auth.domain.interfaces.repositories import AuthRepository

logger = logging.getLogger(__name__)


async def revoke_reused_refresh_token(
    repository: AuthRepository,
    outbox: EventOutbox,
    access_state: AccessStateStore,
    *,
    token_hash: str,
    kind: SessionKind,
    at: datetime,
) -> bool:
    """A rotated refresh token presented again (D-10): revoke its session in the caller's
    transaction and return True, so the caller commits the revocation and then refuses the token.

    Only a session of `kind` is touched: an app token presented to the staff refresh (or the
    reverse) is just unknown (epic-2 X9). The previous token of a session that is revoked already
    is SESSION_REVOKED, not a reuse. As in every revocation the tombstone is written before the
    commit (fail closed): a Redis failure raises DEPENDENCY_UNAVAILABLE, the caller rolls the
    revocation back and the next presentation of the token is detected as a reuse again.
    """
    reused = await repository.get_session_by_previous_refresh_hash_for_update(token_hash)
    if reused is None or reused.kind != kind.value:
        return False
    if reused.revoked_at is not None:
        raise SessionRevokedError()
    logger.warning("refresh_token_reused session_id=%s kind=%s", reused.id, kind.value)
    revoked = await repository.revoke_sessions(
        [reused.id],
        revoked_at=at,
        reason=RevokeReason.TOKEN_REUSE.value,
        revoked_by_session_id=None,
    )
    for session_id in revoked:
        await outbox.emit(
            session_revoked_event(
                user_id=reused.user_id,
                session_id=session_id,
                reason=RevokeReason.TOKEN_REUSE.value,
                revoked_by_session_id=None,
                at=at,
            )
        )
    try:
        await access_state.mark_sessions_revoked(revoked)
    except DependencyUnavailableError:
        logger.error("refresh_reuse_revocation_rolled_back session_id=%s", reused.id, exc_info=True)
        raise
    return True
