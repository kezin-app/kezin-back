import hmac

from app.modules.auth.domain.exceptions import ProviderTokenInvalidError, ProviderUnavailableError
from app.modules.auth.domain.interfaces.integrations import VerifiedProviderIdentity
from app.modules.auth.infrastructure.integrations._provider_token_claims import (
    nonce_hash,
    verified_claims,
    verified_identity,
)
from app.modules.auth.infrastructure.integrations.cached_jwks import CachedJwks

APPLE_ISSUER = "https://appleid.apple.com"


class AppleIdentityTokenVerifier:
    """Sign in with Apple identity tokens: `aud` is the app's bundle id."""

    provider = "apple"

    def __init__(self, keys: CachedJwks, *, bundle_id: str) -> None:
        self._keys = keys
        self._bundle_id = bundle_id

    async def verify(self, identity_token: str, *, raw_nonce: str) -> VerifiedProviderIdentity:
        if not self._bundle_id:
            raise ProviderUnavailableError(provider=self.provider, reason="not_configured")
        claims = await verified_claims(
            identity_token,
            provider=self.provider,
            keys=self._keys,
            audience=self._bundle_id,
            issuer=APPLE_ISSUER,
        )
        nonce = claims.get("nonce")
        if not isinstance(nonce, str) or not hmac.compare_digest(
            nonce.encode(), nonce_hash(raw_nonce).encode()
        ):
            raise ProviderTokenInvalidError(provider=self.provider, reason="nonce")
        return verified_identity(claims)
