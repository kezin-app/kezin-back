"""What `AppleIdentityTokenVerifier` and `GoogleIdTokenVerifier` share (auth.md §5.1 external
adapters).

Both verify an RS256 JWT against the provider's cached JWKS: signature, issuer, audience and
expiry; Apple also the nonce. A failed check raises PROVIDER_TOKEN_INVALID with the check's
name in the log context; the token and its claims are never logged.
"""

import hashlib
from collections.abc import Container, Mapping
from typing import Any

import jwt

from app.modules.auth.domain.exceptions import ProviderTokenInvalidError
from app.modules.auth.domain.interfaces.integrations import VerifiedProviderIdentity
from app.modules.auth.infrastructure.integrations._jwks import SIGNING_ALGORITHM
from app.modules.auth.infrastructure.integrations.cached_jwks import CachedJwks

# Clock skew tolerated on `exp` and `iat`.
LEEWAY_SECONDS = 30
_REQUIRED_CLAIMS = ["iss", "aud", "exp", "iat", "sub"]
_MAX_SUBJECT_LENGTH = 255  # auth_identities.subject
_MAX_EMAIL_LENGTH = 320  # auth_identities.email


async def verified_claims(
    token: str,
    *,
    provider: str,
    keys: CachedJwks,
    audience: str | list[str],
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


def verified_identity(claims: Mapping[str, Any]) -> VerifiedProviderIdentity:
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
