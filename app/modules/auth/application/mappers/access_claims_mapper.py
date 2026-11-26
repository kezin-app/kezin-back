"""Claim set of an access token (auth.md §2.2, user decision 2026-11-25).

An access token carries exactly `sub`, `sid`, `kind`, `role`, `scope`, `ver`, `iat` and `exp`.
A missing claim, an unknown claim (for example epic 1's provisional `restriction` and
`blocked_until`) or a value outside the contract makes the token invalid (fail closed). Only
claim names and defect kinds are logged, never values or the token.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, get_args
from uuid import UUID

from app.common.authorization.restriction import SessionScope
from app.common.contracts.accounts import AccountRole
from app.modules.auth.domain.enums import SessionKind
from app.modules.auth.domain.exceptions import InvalidTokenError

logger = logging.getLogger(__name__)

ACCESS_TOKEN_CLAIMS: Final = frozenset({"sub", "sid", "kind", "role", "scope", "ver", "iat", "exp"})
CONTRACT_ROLES: Final = frozenset(get_args(AccountRole))


def _invalid_claim(claim: str, reason: str) -> InvalidTokenError:
    logger.warning("access_token_claim_invalid claim=%s reason=%s", claim, reason)
    return InvalidTokenError()


@dataclass(frozen=True, slots=True)
class AccessClaims:
    user_id: UUID
    session_id: UUID
    kind: SessionKind
    role: str
    scope: SessionScope
    authorization_version: int
    expires_at: datetime


def _uuid(payload: Mapping[str, object], claim: str) -> UUID:
    value = payload[claim]
    if not isinstance(value, str):
        raise _invalid_claim(claim, "not_a_string")
    try:
        return UUID(value)
    except ValueError as exc:
        raise _invalid_claim(claim, "not_a_uuid") from exc


def _choice[Choice](
    payload: Mapping[str, object], claim: str, choices: Mapping[str, Choice]
) -> Choice:
    value = payload[claim]
    if not isinstance(value, str) or value not in choices:
        raise _invalid_claim(claim, "unknown_value")
    return choices[value]


def _integer(payload: Mapping[str, object], claim: str) -> int:
    value = payload[claim]
    if isinstance(value, bool) or not isinstance(value, int):
        raise _invalid_claim(claim, "not_an_integer")
    return value


def parse_access_token_claims(payload: Mapping[str, object]) -> AccessClaims:
    """Read the claims of a decoded, signature- and expiry-checked access token."""
    unknown = sorted(set(payload) - ACCESS_TOKEN_CLAIMS)
    if unknown:
        raise _invalid_claim(",".join(unknown), "unknown_claim")
    missing = sorted(ACCESS_TOKEN_CLAIMS - set(payload))
    if missing:
        raise _invalid_claim(",".join(missing), "missing_claim")
    version = _integer(payload, "ver")
    if version < 1:
        raise _invalid_claim("ver", "not_positive")
    _integer(payload, "iat")
    expires = _integer(payload, "exp")
    try:
        expires_at = datetime.fromtimestamp(expires, UTC)
    except (OverflowError, OSError, ValueError) as exc:
        raise _invalid_claim("exp", "out_of_range") from exc
    return AccessClaims(
        user_id=_uuid(payload, "sub"),
        session_id=_uuid(payload, "sid"),
        kind=_choice(payload, "kind", {kind.value: kind for kind in SessionKind}),
        role=_choice(payload, "role", {role: role for role in CONTRACT_ROLES}),
        scope=_choice(payload, "scope", {scope.value: scope for scope in SessionScope}),
        authorization_version=version,
        expires_at=expires_at,
    )
