"""Google ID token verification (story 2-6), with local keys."""

import asyncio
import time
from typing import Any

import pytest

from app.modules.auth.domain.exceptions import ProviderUnavailableError
from app.modules.auth.infrastructure.integrations.google_id_token_verifier import GOOGLE_ISSUERS
from tests.auth.provider_keys import GOOGLE_CLIENT_IDS, LocalProvider, google_claims, sign
from tests.auth.provider_verifiers import KID, google_verifier, invalid_reason


@pytest.mark.parametrize("platform", ["ios", "android", "web"])
@pytest.mark.parametrize("issuer", GOOGLE_ISSUERS)
def test_google_accepts_both_issuers_with_the_platform_audience(platform: str, issuer: str) -> None:
    verifier = google_verifier(LocalProvider(KID))

    identity = asyncio.run(
        verifier.verify(sign(google_claims(platform, iss=issuer), kid=KID), platform=platform)
    )

    assert identity.subject == "109876543210987654321"
    assert identity.email == "synthetic.user@gmail.example"


def test_google_accepts_the_web_audience_of_an_android_token_issued_to_the_android_client() -> None:
    verifier = google_verifier(LocalProvider(KID))
    claims = google_claims(
        "android", aud=GOOGLE_CLIENT_IDS["web"], azp=GOOGLE_CLIENT_IDS["android"]
    )

    identity = asyncio.run(verifier.verify(sign(claims, kid=KID), platform="android"))

    assert identity.subject == "109876543210987654321"


def test_google_refuses_an_audience_that_is_not_one_of_the_app_clients() -> None:
    verifier = google_verifier(LocalProvider(KID))
    claims = google_claims("android", aud="synthetic-foreign.apps.googleusercontent.com")

    assert invalid_reason(verifier.verify(sign(claims, kid=KID), platform="android")) == "audience"


@pytest.mark.parametrize(
    ("claims", "reason"),
    [
        ({"iss": "https://accounts.google.example"}, "issuer"),
        ({"exp": int(time.time()) - 120, "iat": int(time.time()) - 720}, "expired"),
        ({"sub": None}, "claim_missing"),
        ({"iat": None}, "claim_missing"),
    ],
)
def test_each_google_claim_is_checked(claims: dict[str, Any], reason: str) -> None:
    verifier = google_verifier(LocalProvider(KID))

    token = sign(google_claims("web", **claims), kid=KID)

    assert invalid_reason(verifier.verify(token, platform="web")) == reason


def test_google_without_a_client_id_for_the_platform_is_unavailable() -> None:
    verifier = google_verifier(LocalProvider(KID), web="", ios=GOOGLE_CLIENT_IDS["ios"])

    with pytest.raises(ProviderUnavailableError) as error:
        asyncio.run(verifier.verify(sign(google_claims("web"), kid=KID), platform="web"))

    assert error.value.log_context["reason"] == "not_configured"


@pytest.mark.parametrize(
    ("verified", "kept"), [(True, True), ("true", True), (False, False), (None, False)]
)
def test_google_keeps_the_email_only_when_verified(verified: Any, kept: bool) -> None:
    verifier = google_verifier(LocalProvider(KID))

    identity = asyncio.run(
        verifier.verify(
            sign(google_claims("web", email_verified=verified), kid=KID), platform="web"
        )
    )

    assert identity.email == ("synthetic.user@gmail.example" if kept else None)


@pytest.mark.parametrize(
    ("azp", "accepted"),
    [
        (None, True),
        (GOOGLE_CLIENT_IDS["android"], True),
        ("synthetic-foreign.apps.googleusercontent.com", False),
        (["synthetic-list"], False),
    ],
)
def test_google_azp_must_be_one_of_the_configured_clients(azp: Any, accepted: bool) -> None:
    verifier = google_verifier(LocalProvider(KID))
    token = sign(google_claims("web", azp=azp), kid=KID)

    if accepted:
        asyncio.run(verifier.verify(token, platform="web"))
    else:
        assert invalid_reason(verifier.verify(token, platform="web")) == "authorized_party"
