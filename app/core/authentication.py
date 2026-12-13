from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.common.authorization.entities import CurrentPrincipal, StaffPrincipal
from app.common.authorization.enums import StaffRole, UserRole
from app.common.authorization.restricted_session import (
    mark_restricted_session_gate,
    reject_restricted_session,
    restricted_session_allowed,
    restricted_session_gate,
    session_authenticator,
)
from app.common.authorization.staff_guard import (
    StaffPrincipalDependency,
    staff_authenticator,
    staff_role_guard,
)
from app.common.exceptions.base import ForbiddenError, UnauthorizedError
from app.core.dependencies import get_access_token_service
from app.modules.auth.public.access_token_service import AuthAccessTokenService

# Named as the contract's security scheme so served operations declare `UserBearer`.
http_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="UserBearer",
    bearerFormat="JWT",
    description="Access token of an app user (role user). Trace BRQ-01 S3, S4, S8.",
)


# The contract's `StaffBearer` of every `/v1/admin` operation except sign-in, password setup and
# refresh (BRQ-13 R11, A16; Decision D-10).
staff_http_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="StaffBearer",
    bearerFormat="JWT",
    description=(
        "Access token of a staff account (role super_admin, admin, moderator or support), "
        "issued after e-mail + password sign-in (no MFA, Decision D-32). Trace BRQ-13 R11, A16."
    ),
)


@session_authenticator
async def _authenticate_access_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(http_bearer)],
    service: Annotated[AuthAccessTokenService, Depends(get_access_token_service)],
) -> CurrentPrincipal:
    """Validate the bearer token against its session and the account (story 2-2); restricted
    sessions pass. Routes never declare it directly."""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError()
    return await service.authenticate(credentials.credentials)


# A request the Web Admin sends on its own (the badge poll): authorized as any other, but not
# activity of the staff member (BRQ-13 A16; Decision D-37). The header can only shorten a session.
BACKGROUND_REQUEST_HEADER = "X-Background-Request"


@staff_authenticator
async def _authenticate_staff_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(staff_http_bearer)],
    service: Annotated[AuthAccessTokenService, Depends(get_access_token_service)],
) -> StaffPrincipal:
    """Validate a `kind = staff` bearer token against its session, the idle expiry and the
    account, and record the request as activity unless it is marked as a background request
    (CAP-4). Routes never declare it directly; they name their roles with
    `require_staff_roles`."""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError()
    is_background = request.headers.get(BACKGROUND_REQUEST_HEADER, "").lower() == "true"
    return await service.authenticate_staff(
        credentials.credentials, record_activity=not is_background
    )


def require_staff_roles(*allowed_roles: StaffRole) -> StaffPrincipalDependency:
    """The only way a `/v1/admin` route declares access: the staff principal when its role is in
    `allowed_roles`, else 403 FORBIDDEN (DEC-C10). A test fails for an admin route without it."""
    return staff_role_guard(_authenticate_staff_token, allowed_roles)


ALL_STAFF_ROLES = tuple(StaffRole)

# Default user dependency: rejects a restricted session (a suspended or banned account, or scope
# account_restricted) with ACCOUNT_SUSPENDED / ACCOUNT_BANNED (403), fail closed (AD-18).
get_current_principal = restricted_session_gate(_authenticate_access_token)

# The only opt-in for routes whose contract operation has `x-allow-restricted-session: true`.
get_restricted_session_principal = restricted_session_allowed(_authenticate_access_token)


_BEARER_SCHEME = "bearer"


@mark_restricted_session_gate
async def get_optional_principal(
    request: Request,
    service: Annotated[AuthAccessTokenService, Depends(get_access_token_service)],
) -> CurrentPrincipal | None:
    """The guest-or-user dependency of an operation with `security: [{}, UserBearer]`: no
    `Authorization` header is a guest (`None`); a header is validated like the default user
    dependency, so a bad or restricted token is refused and never read as a guest."""
    authorization = request.headers.get("Authorization")
    if authorization is None:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != _BEARER_SCHEME or not token.strip():
        raise UnauthorizedError()
    return reject_restricted_session(await service.authenticate(token.strip()))


async def get_current_user_id(
    principal: Annotated[CurrentPrincipal, Depends(get_current_principal)],
) -> UUID:
    return principal.user_id


async def get_current_session_id(
    principal: Annotated[CurrentPrincipal, Depends(get_current_principal)],
) -> UUID:
    return principal.session_id


async def get_restricted_session_user_id(
    principal: Annotated[CurrentPrincipal, Depends(get_restricted_session_principal)],
) -> UUID:
    return principal.user_id


async def get_restricted_session_session_id(
    principal: Annotated[CurrentPrincipal, Depends(get_restricted_session_principal)],
) -> UUID:
    return principal.session_id


def require_roles(*allowed_roles: UserRole):
    async def dependency(
        principal: Annotated[CurrentPrincipal, Depends(get_current_principal)],
    ) -> CurrentPrincipal:
        if principal.role not in allowed_roles:
            raise ForbiddenError()
        return principal

    return dependency


OptionalPrincipalDep = Annotated[CurrentPrincipal | None, Depends(get_optional_principal)]
CurrentUserIdDep = Annotated[UUID, Depends(get_current_user_id)]
CurrentSessionIdDep = Annotated[UUID, Depends(get_current_session_id)]
CurrentPrincipalDep = Annotated[CurrentPrincipal, Depends(get_current_principal)]

# Opt-in aliases: declaring one of them is what `RestrictedSessionAllowed` means for a route.
RestrictedSessionAllowed = Annotated[CurrentPrincipal, Depends(get_restricted_session_principal)]
RestrictedSessionUserIdDep = Annotated[UUID, Depends(get_restricted_session_user_id)]
RestrictedSessionIdDep = Annotated[UUID, Depends(get_restricted_session_session_id)]

# Any signed-in staff member (the operations whose contract lists all four roles).
CurrentStaffDep = Annotated[StaffPrincipal, Depends(require_staff_roles(*ALL_STAFF_ROLES))]
