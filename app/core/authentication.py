from typing import Annotated
from uuid import UUID

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.common.authorization.entities import CurrentPrincipal
from app.common.authorization.enums import UserRole
from app.common.authorization.repositories import AccessStateStore, AuthorizationIdentityRepository
from app.common.authorization.restricted_session import (
    restricted_session_allowed,
    restricted_session_gate,
    session_authenticator,
)
from app.common.exceptions.base import ForbiddenError, UnauthorizedError
from app.core.config import get_settings
from app.core.dependencies import (
    get_access_state_store,
    get_auth_repository,
    get_authorization_identity_repository,
)
from app.modules.auth.application.use_cases.validate_access_token import ValidateAccessTokenUseCase
from app.modules.auth.domain.repositories import AuthRepository
from app.modules.auth.domain.services import TokenService
from app.modules.auth.infrastructure.jwt_token_service import JwtTokenService

http_bearer = HTTPBearer(auto_error=False)


def get_access_token_service() -> TokenService:
    settings = get_settings()
    return JwtTokenService(
        secret=settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
        access_expire_minutes=settings.access_token_expire_minutes,
        refresh_expire_days=settings.refresh_token_expire_days,
    )


def validate_access_token_use_case(
    auth_repo: AuthRepository = Depends(get_auth_repository),
    identity_repo: AuthorizationIdentityRepository = Depends(get_authorization_identity_repository),
    token_service: TokenService = Depends(get_access_token_service),
    access_state_store: AccessStateStore = Depends(get_access_state_store),
) -> ValidateAccessTokenUseCase:
    return ValidateAccessTokenUseCase(
        auth_repo,
        identity_repo,
        token_service,
        access_state_store,
    )


@session_authenticator
async def _authenticate_access_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(http_bearer)],
    use_case: Annotated[ValidateAccessTokenUseCase, Depends(validate_access_token_use_case)],
) -> CurrentPrincipal:
    """Validate the bearer token; restricted sessions pass. Routes never declare it directly."""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError()
    return await use_case.execute(credentials.credentials)


# Default user dependency: rejects a restricted session (scope account_restricted) with
# ACCOUNT_SUSPENDED / ACCOUNT_BANNED (403), fail closed (AD-18).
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
