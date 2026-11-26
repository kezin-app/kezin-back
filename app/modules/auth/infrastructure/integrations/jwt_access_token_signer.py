from datetime import UTC, datetime, timedelta

import jwt
from jwt import ExpiredSignatureError, PyJWTError

from app.modules.auth.domain.exceptions import InvalidTokenError, TokenExpiredError
from app.modules.auth.domain.interfaces.integrations import (
    AccessTokenPayload,
    AccessTokenSigner,
    SignedAccessToken,
)


class JwtAccessTokenSigner(AccessTokenSigner):
    """Signs and checks access tokens with exactly the contract claims (auth.md §2.2).

    Claims: `sub`, `sid`, `kind`, `role`, `scope`, `ver`, `iat`, `exp`. The claim set itself
    is checked by the application (`access_claims_mapper.parse_access_token_claims`).
    """

    def __init__(self, *, secret: str, algorithm: str, access_expire_minutes: int) -> None:
        if access_expire_minutes < 1:
            raise ValueError("the access token lifetime must be at least one minute")
        self._secret = secret
        self._algorithm = algorithm
        self._access_ttl = timedelta(minutes=access_expire_minutes)

    def create_access_token(self, payload: AccessTokenPayload) -> SignedAccessToken:
        now = datetime.now(UTC).replace(microsecond=0)
        expires_at = now + self._access_ttl
        claims = {
            "sub": str(payload.user_id),
            "sid": str(payload.session_id),
            "kind": payload.kind,
            "role": payload.role,
            "scope": payload.scope,
            "ver": payload.authorization_version,
            "iat": int(now.timestamp()),
            "exp": int(expires_at.timestamp()),
        }
        token = jwt.encode(claims, self._secret, algorithm=self._algorithm)
        return SignedAccessToken(token=token, expires_at=expires_at)

    def decode_access_token(self, token: str) -> dict[str, object]:
        try:
            result = jwt.decode(
                token,
                self._secret,
                algorithms=[self._algorithm],
                options={"require": ["exp", "iat"]},
            )
        except ExpiredSignatureError as exc:
            raise TokenExpiredError() from exc
        except PyJWTError as exc:
            raise InvalidTokenError() from exc
        if not isinstance(result, dict):
            raise InvalidTokenError()
        return result
