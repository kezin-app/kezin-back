import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from app.common.authorization.restriction import SessionRestriction, SessionScope
from app.modules.auth.domain.exceptions import InvalidTokenError

logger = logging.getLogger(__name__)

SCOPE_CLAIM = "scope"
RESTRICTION_CLAIM = "restriction"
BLOCKED_UNTIL_CLAIM = "blocked_until"


def _invalid_claim(claim: str, reason: str) -> InvalidTokenError:
    logger.warning("access_token_claim_invalid claim=%s reason=%s", claim, reason)
    return InvalidTokenError()


def _blocked_until(payload: Mapping[str, object]) -> datetime | None:
    if BLOCKED_UNTIL_CLAIM not in payload:
        return None
    value = payload[BLOCKED_UNTIL_CLAIM]
    # A JWT NumericDate: seconds since the epoch, UTC.
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise _invalid_claim(BLOCKED_UNTIL_CLAIM, "not_numeric_date")
    try:
        return datetime.fromtimestamp(value, UTC)
    except (OverflowError, OSError, ValueError) as exc:
        raise _invalid_claim(BLOCKED_UNTIL_CLAIM, "out_of_range") from exc


@dataclass(frozen=True, slots=True)
class SessionClaims:
    scope: SessionScope | None
    restriction: SessionRestriction | None


def parse_session_claims(payload: Mapping[str, object]) -> SessionClaims:
    """Read the session scope claims of a decoded, signature-checked access token.

    A token without `scope` (template) or with scope `full` is unrestricted and must not carry
    restriction claims. Scope `account_restricted` carries them; any other scope value is an
    invalid token (fail closed). A missing or unknown `restriction` value is kept for the gate,
    which treats it as a ban.
    """
    scope: SessionScope | None = None
    if SCOPE_CLAIM in payload:
        raw_scope = payload[SCOPE_CLAIM]
        if not isinstance(raw_scope, str) or raw_scope not in set(SessionScope):
            raise _invalid_claim(SCOPE_CLAIM, "unknown_scope")
        scope = SessionScope(raw_scope)
    if scope is not SessionScope.ACCOUNT_RESTRICTED:
        for claim in (RESTRICTION_CLAIM, BLOCKED_UNTIL_CLAIM):
            if claim in payload:
                raise _invalid_claim(claim, "without_restricted_scope")
        return SessionClaims(scope=scope, restriction=None)
    restriction = payload.get(RESTRICTION_CLAIM)
    return SessionClaims(
        scope=scope,
        restriction=SessionRestriction(
            # A value of another JSON type is an unknown restriction, as is an unknown string.
            restriction=None if restriction is None else str(restriction),
            blocked_until=_blocked_until(payload),
        ),
    )
