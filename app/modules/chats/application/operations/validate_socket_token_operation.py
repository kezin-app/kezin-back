from app.common.contracts.access_tokens import AccessTokenClaims, AccessTokenService
from app.common.exceptions.base import ApplicationError
from app.modules.chats.domain.exceptions import ChatSocketRefusedError
from app.modules.chats.domain.rules.socket_session import (
    CLOSE_UNAUTHORIZED,
    close_code_for_token_error,
    refusal_of_claims,
)


async def validate_socket_token(tokens: AccessTokenService, token: str | None) -> AccessTokenClaims:
    """The claims of a token that may hold a chat socket (chats.yaml `chats_connect_socket`;
    AD-13; Decision D-CHT-40). A missing or refused token is `ChatSocketRefusedError` with 4401
    or 4403; a Redis or PostgreSQL failure of the validation propagates. The token is never
    logged."""
    if not token:
        raise ChatSocketRefusedError(CLOSE_UNAUTHORIZED)
    try:
        claims = await tokens.validate(token)
    except ApplicationError as error:
        close_code = close_code_for_token_error(error.code)
        if close_code is None:
            raise
        raise ChatSocketRefusedError(close_code) from error
    refusal = refusal_of_claims(kind=claims.kind, scope=claims.scope, status=claims.status)
    if refusal is not None:
        raise ChatSocketRefusedError(refusal)
    return claims
