"""Locally generated provider signing keys for Apple / Google sign-in tests (no network).

`LocalProvider` plays the provider: it holds RSA keys, serves them as a JWKS through the
verifier's `JwksFetcher` port and signs identity tokens with them.
"""

import time
from collections.abc import Mapping
from functools import cache
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

from app.modules.auth.infrastructure.integrations._jwks import JwksResponse, JwksUnavailable
from app.modules.auth.infrastructure.integrations._provider_token_claims import nonce_hash
from app.modules.auth.infrastructure.integrations.apple_identity_token_verifier import APPLE_ISSUER
from app.modules.auth.infrastructure.integrations.google_id_token_verifier import GOOGLE_ISSUERS

APPLE_BUNDLE_ID = "kz.kezin.synthetic"
GOOGLE_CLIENT_IDS = {
    "ios": "synthetic-ios.apps.googleusercontent.com",
    "android": "synthetic-android.apps.googleusercontent.com",
    "web": "synthetic-web.apps.googleusercontent.com",
}
RAW_NONCE = "synthetic-raw-nonce-0123456789"


@cache
def rsa_key(name: str) -> RSAPrivateKey:
    """One RSA key per name, generated once per test run."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def public_jwk(kid: str, key: RSAPrivateKey) -> dict[str, Any]:
    jwk: dict[str, Any] = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return jwk


class LocalProvider:
    """A provider whose JWKS (by `kid`) the test controls; also the `JwksFetcher` port."""

    def __init__(self, *kids: str, max_age_seconds: float | None = 3600.0) -> None:
        self.published: dict[str, RSAPrivateKey] = {kid: rsa_key(kid) for kid in kids}
        self.max_age_seconds = max_age_seconds
        self.available = True
        self.fetches = 0

    def publish(self, kid: str) -> None:
        self.published[kid] = rsa_key(kid)

    async def fetch(self) -> JwksResponse:
        self.fetches += 1
        if not self.available:
            raise JwksUnavailable("synthetic outage")
        return JwksResponse(
            document={"keys": [public_jwk(kid, key) for kid, key in self.published.items()]},
            max_age_seconds=self.max_age_seconds,
        )


def sign(
    claims: Mapping[str, Any],
    *,
    kid: str,
    key: RSAPrivateKey | None = None,
    algorithm: str = "RS256",
) -> str:
    signing_key: Any = key if key is not None else rsa_key(kid)
    return jwt.encode(dict(claims), signing_key, algorithm=algorithm, headers={"kid": kid})


def apple_claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": APPLE_ISSUER,
        "aud": APPLE_BUNDLE_ID,
        "sub": "001234.synthetic-apple-subject.0001",
        "iat": now,
        "exp": now + 600,
        "nonce": nonce_hash(RAW_NONCE),
        "email": "synthetic@privaterelay.appleid.com",
        "email_verified": "true",
    }
    claims.update(overrides)
    return {key: value for key, value in claims.items() if value is not None}


def google_claims(platform: str = "web", **overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": GOOGLE_ISSUERS[0],
        "aud": GOOGLE_CLIENT_IDS[platform],
        "azp": GOOGLE_CLIENT_IDS[platform],
        "sub": "109876543210987654321",
        "iat": now,
        "exp": now + 600,
        "email": "synthetic.user@gmail.example",
        "email_verified": True,
    }
    claims.update(overrides)
    return {key: value for key, value in claims.items() if value is not None}
