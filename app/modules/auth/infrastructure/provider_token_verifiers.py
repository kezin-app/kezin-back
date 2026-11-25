"""`AppleIdentityTokenVerifier` and `GoogleIdTokenVerifier` (auth.md §5.1 external adapters).

Both verify an RS256 JWT against the provider's cached JWKS: signature, issuer, audience and
expiry; Apple also the nonce. A failed check raises PROVIDER_TOKEN_INVALID with the check's
name in the log context; the token and its claims are never logged.
"""

import hashlib
import hmac
from collections.abc import Container, Mapping
from typing import Any

import jwt

from app.modules.auth.domain.exceptions import ProviderTokenInvalidError, ProviderUnavailableError
from app.modules.auth.domain.services import VerifiedProviderIdentity
from app.modules.auth.infrastructure.jwks import SIGNING_ALGORITHM, CachedJwks

APPLE_ISSUER = "https://appleid.apple.com"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
# Clock skew tolerated on `exp` and `iat`.
LEEWAY_SECONDS = 30
_REQUIRED_CLAIMS = ["iss", "aud", "exp", "iat", "sub"]
_MAX_SUBJECT_LENGTH = 255  # auth_identities.subject
_MAX_EMAIL_LENGTH = 320  # auth_identities.email


async def _verified_claims(
    token: str,
    *,
    provider: str,
    keys: CachedJwks,
    audience: str,
    issuer: str | Container[str],
) -> dict[str, Any]:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as error:
        raise ProviderTokenInvalidError(provider=provider, reason="malformed") from error
    if header.get("alg") != SIGNING_ALGORITHM:
        raise ProviderTokenInvalidError(provider=provider, reason="algorithm")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise ProviderTokenInvalidError(provider=provider, reason="kid_missing")
    key = await keys.signing_key(kid)
    if key is None:
        raise ProviderTokenInvalidError(provider=provider, reason="kid_unknown")
    try:
        claims = jwt.decode(
            token,
            key=key,
            algorithms=[SIGNING_ALGORITHM],
            audience=audience,
            issuer=issuer,
            leeway=LEEWAY_SECONDS,
            options={"require": _REQUIRED_CLAIMS},
        )
    except jwt.ExpiredSignatureError as error:
        raise ProviderTokenInvalidError(provider=provider, reason="expired") from error
    except jwt.InvalidSignatureError as error:
        raise ProviderTokenInvalidError(provider=provider, reason="signature") from error
    except jwt.InvalidAudienceError as error:
        raise ProviderTokenInvalidError(provider=provider, reason="audience") from error
    except jwt.InvalidIssuerError as error:
        raise ProviderTokenInvalidError(provider=provider, reason="issuer") from error
    except jwt.MissingRequiredClaimError as error:
        raise ProviderTokenInvalidError(provider=provider, reason="claim_missing") from error
    except jwt.PyJWTError as error:
        raise ProviderTokenInvalidError(provider=provider, reason="claims") from error
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject or len(subject) > _MAX_SUBJECT_LENGTH:
        raise ProviderTokenInvalidError(provider=provider, reason="subject")
    return claims


def _identity(claims: Mapping[str, Any]) -> VerifiedProviderIdentity:
    """The provider e-mail is kept only when the provider marks it verified (`email_verified`:
    Google sends `true`, Apple the string `"true"`)."""
    email = claims.get("email")
    verified = claims.get("email_verified")
    if verified is not True and verified != "true":
        email = None
    if not isinstance(email, str) or not email or len(email) > _MAX_EMAIL_LENGTH:
        email = None
    return VerifiedProviderIdentity(subject=claims["sub"], email=email)


def nonce_hash(raw_nonce: str) -> str:
    """The SHA-256 hex the client puts into the Apple request for `raw_nonce`."""
    return hashlib.sha256(raw_nonce.encode()).hexdigest()


class AppleIdentityTokenVerifier:
    """Sign in with Apple identity tokens: `aud` is the app's bundle id."""

    provider = "apple"

    def __init__(self, keys: CachedJwks, *, bundle_id: str) -> None:
        self._keys = keys
        self._bundle_id = bundle_id

    async def verify(self, identity_token: str, *, raw_nonce: str) -> VerifiedProviderIdentity:
        if not self._bundle_id:
            raise ProviderUnavailableError(provider=self.provider, reason="not_configured")
        claims = await _verified_claims(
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
        return _identity(claims)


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
        claims = await _verified_claims(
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
        return _identity(claims)
