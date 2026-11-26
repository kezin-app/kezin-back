"""Apple identity token verification (story 2-6), with local keys."""

import asyncio
import time
from typing import Any

import pytest

from app.modules.auth.domain.exceptions import ProviderUnavailableError
from tests.auth.provider_keys import RAW_NONCE, LocalProvider, apple_claims, rsa_key, sign
from tests.auth.provider_verifiers import KID, apple_verifier, invalid_reason


def test_a_valid_apple_token_gives_the_subject_and_email() -> None:
    verifier = apple_verifier(LocalProvider(KID))

    identity = asyncio.run(verifier.verify(sign(apple_claims(), kid=KID), raw_nonce=RAW_NONCE))

    assert identity.subject == "001234.synthetic-apple-subject.0001"
    assert identity.email == "synthetic@privaterelay.appleid.com"


def test_an_apple_token_without_email_gives_none() -> None:
    verifier = apple_verifier(LocalProvider(KID))

    identity = asyncio.run(
        verifier.verify(sign(apple_claims(email=None), kid=KID), raw_nonce=RAW_NONCE)
    )

    assert identity.email is None


@pytest.mark.parametrize(
    ("claims", "reason"),
    [
        ({"iss": "https://appleid.example.com"}, "issuer"),
        ({"aud": "kz.other.app"}, "audience"),
        ({"exp": int(time.time()) - 120, "iat": int(time.time()) - 720}, "expired"),
        ({"nonce": None}, "nonce"),
        ({"sub": None}, "claim_missing"),
        ({"exp": None}, "claim_missing"),
        ({"sub": ""}, "subject"),
        ({"sub": "x" * 256}, "subject"),
    ],
)
def test_each_apple_claim_is_checked(claims: dict[str, Any], reason: str) -> None:
    verifier = apple_verifier(LocalProvider(KID))

    token = sign(apple_claims(**claims), kid=KID)

    assert invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == reason


def test_a_nonce_mismatch_is_invalid() -> None:
    verifier = apple_verifier(LocalProvider(KID))

    token = sign(apple_claims(), kid=KID)

    assert invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE + "x")) == "nonce"


def test_a_raw_nonce_claim_instead_of_its_hash_is_invalid() -> None:
    verifier = apple_verifier(LocalProvider(KID))

    token = sign(apple_claims(nonce=RAW_NONCE), kid=KID)

    assert invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == "nonce"


def test_a_token_signed_by_another_key_with_a_published_kid_is_invalid() -> None:
    verifier = apple_verifier(LocalProvider(KID))

    token = sign(apple_claims(), kid=KID, key=rsa_key("synthetic-attacker"))

    assert invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == "signature"


@pytest.mark.parametrize("algorithm", ["HS256", "RS512"])
def test_only_rs256_is_accepted(algorithm: str) -> None:
    verifier = apple_verifier(LocalProvider(KID))
    key: Any = "synthetic-hmac-secret-of-at-least-32-bytes" if algorithm == "HS256" else None

    token = sign(apple_claims(), kid=KID, key=key, algorithm=algorithm)

    assert invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == "algorithm"


def test_an_unsigned_token_is_invalid() -> None:
    verifier = apple_verifier(LocalProvider(KID))
    token = sign(apple_claims(), kid=KID)
    header, payload, _ = token.split(".")

    unsigned = f"{header}.{payload}."

    assert invalid_reason(verifier.verify(unsigned, raw_nonce=RAW_NONCE)) == "signature"


@pytest.mark.parametrize("token", ["", "not-a-jwt", "a.b.c"])
def test_a_malformed_token_is_invalid(token: str) -> None:
    verifier = apple_verifier(LocalProvider(KID))

    assert invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == "malformed"


def test_a_token_without_kid_is_invalid() -> None:
    import jwt

    verifier = apple_verifier(LocalProvider(KID))
    token = jwt.encode(apple_claims(), rsa_key(KID), algorithm="RS256")

    assert invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == "kid_missing"


def test_apple_without_a_bundle_id_is_unavailable() -> None:
    provider = LocalProvider(KID)
    verifier = apple_verifier(provider, bundle_id="")

    with pytest.raises(ProviderUnavailableError):
        asyncio.run(verifier.verify(sign(apple_claims(), kid=KID), raw_nonce=RAW_NONCE))

    assert provider.fetches == 0


@pytest.mark.parametrize(
    ("verified", "kept"),
    [("true", True), (True, True), ("false", False), (False, False), (None, False)],
)
def test_apple_keeps_the_email_only_when_verified(verified: Any, kept: bool) -> None:
    verifier = apple_verifier(LocalProvider(KID))

    identity = asyncio.run(
        verifier.verify(sign(apple_claims(email_verified=verified), kid=KID), raw_nonce=RAW_NONCE)
    )

    assert identity.email == ("synthetic@privaterelay.appleid.com" if kept else None)
