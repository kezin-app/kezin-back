from collections.abc import Mapping

from app.modules.auth.domain.exceptions import ProviderTokenInvalidError, ProviderUnavailableError
from app.modules.auth.domain.interfaces.integrations import VerifiedProviderIdentity
from app.modules.auth.infrastructure.integrations._provider_token_claims import (
    verified_claims,
    verified_identity,
)
from app.modules.auth.infrastructure.integrations.cached_jwks import CachedJwks

GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")


class GoogleIdTokenVerifier:
    """Google ID tokens: `aud` is the OAuth client id of the request's platform (R16)."""

    provider = "google"

    def __init__(self, keys: CachedJwks, *, client_ids: Mapping[str, str]) -> None:
        self._keys = keys
        self._client_ids = dict(client_ids)

    async def verify(self, id_token: str, *, platform: str) -> VerifiedProviderIdentity:
        client_id = self._client_ids.get(platform)
        if not client_id:
            raise ProviderUnavailableError(provider=self.provider, reason="not_configured")
        claims = await verified_claims(
            id_token,
            provider=self.provider,
            keys=self._keys,
            audience=client_id,
            issuer=GOOGLE_ISSUERS,
        )
        # `azp`, when present, is the client the token was issued to: one of Kezin's clients.
        azp = claims.get("azp")
        allowed = {value for value in self._client_ids.values() if value}
        if azp is not None and (not isinstance(azp, str) or azp not in allowed):
            raise ProviderTokenInvalidError(provider=self.provider, reason="authorized_party")
        return verified_identity(claims)
