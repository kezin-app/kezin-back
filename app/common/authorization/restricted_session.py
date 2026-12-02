"""Restricted-session gate (AD-18, CAP-9).

A restricted session (a suspended or banned account, or a token with scope
`account_restricted`, decision D-1) reaches only routes that declare the
`RestrictedSessionAllowed` dependency; every other user dependency rejects it with
ACCOUNT_SUSPENDED / ACCOUNT_BANNED (403, `blocked_until`, `status_reason`, `appeal_case_id`). The composition root binds both
builders to the access token validation (`app/core/authentication.py`).
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends
from fastapi.dependencies.models import Dependant

from app.common.authorization.entities import CurrentPrincipal
from app.common.authorization.exceptions import restricted_session_error
from app.common.authorization.restriction import restricted_session_rejection

logger = logging.getLogger(__name__)

PrincipalDependency = Callable[..., Awaitable[CurrentPrincipal]]

_RESTRICTED_SESSION_ATTRIBUTE = "restricted_session_access"
_ALLOWED = "allowed"
_REJECTED = "rejected"
_AUTHENTICATOR = "authenticator"


def reject_restricted_session(principal: CurrentPrincipal) -> CurrentPrincipal:
    """Return an unrestricted principal; raise the account error for a restricted one."""
    rejection = restricted_session_rejection(principal.restriction)
    if rejection is not None:
        if rejection.defect is not None:
            logger.warning(
                "restricted_session_defect defect=%s",
                rejection.defect.value,
                extra={"defect": rejection.defect.value},
            )
        raise restricted_session_error(rejection)
    return principal


def session_authenticator[Dependency: Callable[..., Any]](authenticate: Dependency) -> Dependency:
    """Mark the token validation both builders wrap; a route must never declare it directly."""
    setattr(authenticate, _RESTRICTED_SESSION_ATTRIBUTE, _AUTHENTICATOR)
    return authenticate


def restricted_session_gate(authenticate: Callable[..., Any]) -> PrincipalDependency:
    """The default user dependency: a validated principal whose session is not restricted."""

    async def current_principal(
        principal: Annotated[CurrentPrincipal, Depends(authenticate)],
    ) -> CurrentPrincipal:
        return reject_restricted_session(principal)

    setattr(current_principal, _RESTRICTED_SESSION_ATTRIBUTE, _REJECTED)
    return current_principal


def mark_restricted_session_gate[Dependency: Callable[..., Any]](
    dependency: Dependency,
) -> Dependency:
    """Mark a dependency that rejects a restricted session itself, like the default user
    dependency; the route test counts it as gated."""
    setattr(dependency, _RESTRICTED_SESSION_ATTRIBUTE, _REJECTED)
    return dependency


def restricted_session_allowed(authenticate: Callable[..., Any]) -> PrincipalDependency:
    """The only opt-in: a validated principal, restricted or not.

    Declare it only on a route whose contract operation carries
    `x-allow-restricted-session: true`; a test compares both.
    """

    async def restricted_session_principal(
        principal: Annotated[CurrentPrincipal, Depends(authenticate)],
    ) -> CurrentPrincipal:
        return principal

    setattr(restricted_session_principal, _RESTRICTED_SESSION_ATTRIBUTE, _ALLOWED)
    return restricted_session_principal


def _declared_access(dependant: Dependant) -> set[str]:
    """Markers in a dependency tree; an authenticator counts only outside the two wrappers."""
    declared: set[str] = set()
    pending = [dependant]
    while pending:
        current = pending.pop()
        access = getattr(current.call, _RESTRICTED_SESSION_ATTRIBUTE, None)
        if isinstance(access, str):
            declared.add(access)
            if access in (_ALLOWED, _REJECTED):
                continue
        pending.extend(current.dependencies)
    return declared


def declares_restricted_session_allowed(dependant: Dependant) -> bool:
    """Whether a route's dependency tree contains the `RestrictedSessionAllowed` dependency."""
    return _ALLOWED in _declared_access(dependant)


def declares_restricted_session_gate(dependant: Dependant) -> bool:
    """Whether a route's dependency tree contains a default (gated) user dependency."""
    return _REJECTED in _declared_access(dependant)


def declares_unguarded_authentication(dependant: Dependant) -> bool:
    """Whether a route declares the token validation itself, bypassing both wrappers."""
    return _AUTHENTICATOR in _declared_access(dependant)
