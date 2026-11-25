from typing import Annotated
from uuid import UUID

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.common.authorization.entities import CurrentPrincipal
from app.common.authorization.enums import UserRole
from app.common.authorization.restricted_session import (
    restricted_session_allowed,
    restricted_session_gate,
    session_authenticator,
)
from app.common.exceptions.base import ForbiddenError, UnauthorizedError
from app.core.dependencies import get_access_token_service
from app.modules.auth.application.ports.access_token_service import AuthAccessTokenService

# Named as the contract's security scheme so served operations declare `UserBearer`.
http_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="UserBearer",
    bearerFormat="JWT",
    description="Access token of an app user (role user). Trace BRQ-01 S3, S4, S8.",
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


# Default user dependency: rejects a restricted session (a suspended or banned account, or scope
# account_restricted) with ACCOUNT_SUSPENDED / ACCOUNT_BANNED (403), fail closed (AD-18).
get_current_principal = restricted_session_gate(_authenticate_access_token)

# The only opt-in for routes whose contract operation has `x-allow-restricted-session: true`.
get_restricted_session_principal = restricted_session_allowed(_authenticate_access_token)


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


CurrentUserIdDep = Annotated[UUID, Depends(get_current_user_id)]
CurrentSessionIdDep = Annotated[UUID, Depends(get_current_session_id)]
CurrentPrincipalDep = Annotated[CurrentPrincipal, Depends(get_current_principal)]

# Opt-in aliases: declaring one of them is what `RestrictedSessionAllowed` means for a route.
RestrictedSessionAllowed = Annotated[CurrentPrincipal, Depends(get_restricted_session_principal)]
RestrictedSessionUserIdDep = Annotated[UUID, Depends(get_restricted_session_user_id)]
RestrictedSessionIdDep = Annotated[UUID, Depends(get_restricted_session_session_id)]
