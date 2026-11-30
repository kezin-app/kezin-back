"""Role guard of the `/v1/admin` operations (BRQ-13 R11, AC8; DEC-C10).

`staff_role_guard(authenticate, roles)` is the only way an admin route names its roles: it wraps
the staff token validation and answers 403 FORBIDDEN for a role outside the list. The wrapper
carries the allowed roles, so a test can enumerate every served route and fail when an admin
route has no role list. The staff token validation itself is never declared by a route.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends
from fastapi.dependencies.models import Dependant

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.exceptions.base import ForbiddenError

StaffPrincipalDependency = Callable[..., Awaitable[StaffPrincipal]]

_STAFF_ACCESS_ATTRIBUTE = "staff_access"
_STAFF_ROLES_ATTRIBUTE = "staff_roles"
_AUTHENTICATOR = "authenticator"
_GUARD = "guard"


def staff_authenticator[Dependency: Callable[..., Any]](authenticate: Dependency) -> Dependency:
    """Mark the staff token validation the guard wraps; a route must never declare it."""
    setattr(authenticate, _STAFF_ACCESS_ATTRIBUTE, _AUTHENTICATOR)
    return authenticate


def staff_role_guard(
    authenticate: Callable[..., Any], roles: tuple[StaffRole, ...]
) -> StaffPrincipalDependency:
    """A validated staff principal whose role is in `roles`; any other role is FORBIDDEN."""
    if not roles:
        raise ValueError("a staff operation names at least one role")
    allowed = frozenset(roles)

    async def staff_principal(
        principal: Annotated[StaffPrincipal, Depends(authenticate)],
    ) -> StaffPrincipal:
        if principal.role not in allowed:
            raise ForbiddenError()
        return principal

    setattr(staff_principal, _STAFF_ACCESS_ATTRIBUTE, _GUARD)
    setattr(staff_principal, _STAFF_ROLES_ATTRIBUTE, allowed)
    return staff_principal


def declared_staff_role_lists(dependant: Dependant) -> list[frozenset[StaffRole]]:
    """The role lists of the guards in a route's dependency tree (several guards are allowed;
    all must pass)."""
    declared: list[frozenset[StaffRole]] = []
    pending = [dependant]
    while pending:
        current = pending.pop()
        if getattr(current.call, _STAFF_ACCESS_ATTRIBUTE, None) == _GUARD:
            declared.append(getattr(current.call, _STAFF_ROLES_ATTRIBUTE))
            continue
        pending.extend(current.dependencies)
    return declared


def declares_unguarded_staff_authentication(dependant: Dependant) -> bool:
    """Whether a route declares the staff token validation outside a role guard."""
    pending = [dependant]
    while pending:
        current = pending.pop()
        access = getattr(current.call, _STAFF_ACCESS_ATTRIBUTE, None)
        if access == _AUTHENTICATOR:
            return True
        if access == _GUARD:
            continue
        pending.extend(current.dependencies)
    return False
