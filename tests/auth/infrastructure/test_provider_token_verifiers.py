"""Apple and Google token verification and the JWKS cache (story 2-6), with local keys."""

import asyncio
import http.client
import json
import time
import urllib.error
import urllib.request
from email.message import Message
from typing import Any

import pytest

from app.modules.auth.api.dependencies import get_apple_jwks, get_google_jwks
from app.modules.auth.domain.exceptions import ProviderTokenInvalidError, ProviderUnavailableError
from app.modules.auth.infrastructure.integrations._jwks import (
    DEFAULT_CACHE_SECONDS,
    MAX_CACHE_SECONDS,
    MIN_CACHE_SECONDS,
    JwksResponse,
    JwksUnavailable,
    cache_lifetime,
    signing_keys,
)
from app.modules.auth.infrastructure.integrations.apple_identity_token_verifier import (
    AppleIdentityTokenVerifier,
)
from app.modules.auth.infrastructure.integrations.cached_jwks import CachedJwks
from app.modules.auth.infrastructure.integrations.google_id_token_verifier import (
    GOOGLE_ISSUERS,
    GoogleIdTokenVerifier,
)
from app.modules.auth.infrastructure.integrations.http_jwks_fetcher import (
    APPLE_JWKS_URL,
    GOOGLE_JWKS_URL,
    HttpJwksFetcher,
)
from tests.auth.provider_keys import (
    APPLE_BUNDLE_ID,
    GOOGLE_CLIENT_IDS,
    RAW_NONCE,
    LocalProvider,
    apple_claims,
    google_claims,
    public_jwk,
    rsa_key,
    sign,
)

KID = "synthetic-kid-1"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _apple(
    provider: LocalProvider, clock: Clock | None = None, *, bundle_id: str = APPLE_BUNDLE_ID
) -> AppleIdentityTokenVerifier:
    keys = CachedJwks("apple", provider, clock=clock or Clock())
    return AppleIdentityTokenVerifier(keys, bundle_id=bundle_id)


def _google(
    provider: LocalProvider, clock: Clock | None = None, **client_ids: str
) -> GoogleIdTokenVerifier:
    keys = CachedJwks("google", provider, clock=clock or Clock())
    return GoogleIdTokenVerifier(keys, client_ids=client_ids or GOOGLE_CLIENT_IDS)


def _invalid_reason(call: Any) -> str:
    with pytest.raises(ProviderTokenInvalidError) as error:
        asyncio.run(call)
    assert error.value.code == "PROVIDER_TOKEN_INVALID"
    return str(error.value.log_context["reason"])


# --- Apple claim checks -----------------------------------------------------------------------


def test_a_valid_apple_token_gives_the_subject_and_email() -> None:
    verifier = _apple(LocalProvider(KID))

    identity = asyncio.run(verifier.verify(sign(apple_claims(), kid=KID), raw_nonce=RAW_NONCE))

    assert identity.subject == "001234.synthetic-apple-subject.0001"
    assert identity.email == "synthetic@privaterelay.appleid.com"


def test_an_apple_token_without_email_gives_none() -> None:
    verifier = _apple(LocalProvider(KID))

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
    verifier = _apple(LocalProvider(KID))

    token = sign(apple_claims(**claims), kid=KID)

    assert _invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == reason


def test_a_nonce_mismatch_is_invalid() -> None:
    verifier = _apple(LocalProvider(KID))

    token = sign(apple_claims(), kid=KID)

    assert _invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE + "x")) == "nonce"


def test_a_raw_nonce_claim_instead_of_its_hash_is_invalid() -> None:
    verifier = _apple(LocalProvider(KID))

    token = sign(apple_claims(nonce=RAW_NONCE), kid=KID)

    assert _invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == "nonce"


def test_a_token_signed_by_another_key_with_a_published_kid_is_invalid() -> None:
    verifier = _apple(LocalProvider(KID))

    token = sign(apple_claims(), kid=KID, key=rsa_key("synthetic-attacker"))

    assert _invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == "signature"


@pytest.mark.parametrize("algorithm", ["HS256", "RS512"])
def test_only_rs256_is_accepted(algorithm: str) -> None:
    verifier = _apple(LocalProvider(KID))
    key: Any = "synthetic-hmac-secret-of-at-least-32-bytes" if algorithm == "HS256" else None

    token = sign(apple_claims(), kid=KID, key=key, algorithm=algorithm)

    assert _invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == "algorithm"


def test_an_unsigned_token_is_invalid() -> None:
    verifier = _apple(LocalProvider(KID))
    token = sign(apple_claims(), kid=KID)
    header, payload, _ = token.split(".")

    unsigned = f"{header}.{payload}."

    assert _invalid_reason(verifier.verify(unsigned, raw_nonce=RAW_NONCE)) == "signature"


@pytest.mark.parametrize("token", ["", "not-a-jwt", "a.b.c"])
def test_a_malformed_token_is_invalid(token: str) -> None:
    verifier = _apple(LocalProvider(KID))

    assert _invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == "malformed"


def test_a_token_without_kid_is_invalid() -> None:
    import jwt

    verifier = _apple(LocalProvider(KID))
    token = jwt.encode(apple_claims(), rsa_key(KID), algorithm="RS256")

    assert _invalid_reason(verifier.verify(token, raw_nonce=RAW_NONCE)) == "kid_missing"


def test_apple_without_a_bundle_id_is_unavailable() -> None:
    provider = LocalProvider(KID)
    verifier = _apple(provider, bundle_id="")

    with pytest.raises(ProviderUnavailableError):
        asyncio.run(verifier.verify(sign(apple_claims(), kid=KID), raw_nonce=RAW_NONCE))

    assert provider.fetches == 0


# --- Google claim checks ----------------------------------------------------------------------


@pytest.mark.parametrize("platform", ["ios", "android", "web"])
@pytest.mark.parametrize("issuer", GOOGLE_ISSUERS)
def test_google_accepts_both_issuers_with_the_platform_audience(platform: str, issuer: str) -> None:
    verifier = _google(LocalProvider(KID))

    identity = asyncio.run(
        verifier.verify(sign(google_claims(platform, iss=issuer), kid=KID), platform=platform)
    )

    assert identity.subject == "109876543210987654321"
    assert identity.email == "synthetic.user@gmail.example"


def test_google_refuses_the_audience_of_another_platform() -> None:
    verifier = _google(LocalProvider(KID))

    token = sign(google_claims("ios"), kid=KID)

    assert _invalid_reason(verifier.verify(token, platform="web")) == "audience"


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
    verifier = _google(LocalProvider(KID))

    token = sign(google_claims("web", **claims), kid=KID)

    assert _invalid_reason(verifier.verify(token, platform="web")) == reason


def test_google_without_a_client_id_for_the_platform_is_unavailable() -> None:
    verifier = _google(LocalProvider(KID), web="", ios=GOOGLE_CLIENT_IDS["ios"])

    with pytest.raises(ProviderUnavailableError) as error:
        asyncio.run(verifier.verify(sign(google_claims("web"), kid=KID), platform="web"))

    assert error.value.log_context["reason"] == "not_configured"


# --- JWKS cache -------------------------------------------------------------------------------


def test_keys_are_fetched_once_while_the_cache_is_valid_and_again_after_it_expires() -> None:
    provider = LocalProvider(KID, max_age_seconds=600)
    clock = Clock()
    verifier = _google(provider, clock)
    token = sign(google_claims("web"), kid=KID)

    asyncio.run(verifier.verify(token, platform="web"))
    clock.now += 599
    asyncio.run(verifier.verify(token, platform="web"))
    assert provider.fetches == 1

    clock.now += 2
    asyncio.run(verifier.verify(token, platform="web"))
    assert provider.fetches == 2


def test_a_rotated_key_is_fetched_once_then_verified() -> None:
    provider = LocalProvider(KID)
    clock = Clock()
    verifier = _google(provider, clock)
    asyncio.run(verifier.verify(sign(google_claims("web"), kid=KID), platform="web"))
    provider.publish("synthetic-kid-2")
    clock.now += 60

    identity = asyncio.run(
        verifier.verify(sign(google_claims("web"), kid="synthetic-kid-2"), platform="web")
    )

    assert identity.subject == "109876543210987654321"
    assert provider.fetches == 2


def test_a_kid_the_provider_does_not_publish_is_invalid_after_one_refetch() -> None:
    provider = LocalProvider(KID)
    clock = Clock()
    verifier = _google(provider, clock)
    asyncio.run(verifier.verify(sign(google_claims("web"), kid=KID), platform="web"))
    clock.now += 60

    first = sign(google_claims("web"), kid="synthetic-unknown")
    assert _invalid_reason(verifier.verify(first, platform="web")) == "kid_unknown"
    assert provider.fetches == 2

    # Within the refetch interval another unknown kid does not reach the provider.
    clock.now += 1
    second = sign(google_claims("web"), kid="synthetic-unknown-2")
    assert _invalid_reason(verifier.verify(second, platform="web")) == "kid_unknown"
    assert provider.fetches == 2


def test_unreachable_keys_with_an_empty_cache_are_unavailable() -> None:
    provider = LocalProvider(KID)
    provider.available = False
    verifier = _apple(provider)

    with pytest.raises(ProviderUnavailableError) as error:
        asyncio.run(verifier.verify(sign(apple_claims(), kid=KID), raw_nonce=RAW_NONCE))

    assert error.value.code == "PROVIDER_UNAVAILABLE"
    assert error.value.log_context == {"provider": "apple", "reason": "jwks_unreachable"}


def test_a_valid_cache_is_used_while_the_provider_is_down() -> None:
    provider = LocalProvider(KID, max_age_seconds=600)
    clock = Clock()
    verifier = _google(provider, clock)
    token = sign(google_claims("web"), kid=KID)
    asyncio.run(verifier.verify(token, platform="web"))
    provider.available = False
    clock.now += 300

    identity = asyncio.run(verifier.verify(token, platform="web"))

    assert identity.subject == "109876543210987654321"


def test_an_expired_cache_with_the_provider_down_is_unavailable_and_backs_off() -> None:
    provider = LocalProvider(KID, max_age_seconds=600)
    clock = Clock()
    verifier = _google(provider, clock)
    token = sign(google_claims("web"), kid=KID)
    asyncio.run(verifier.verify(token, platform="web"))
    provider.available = False
    clock.now += 601

    with pytest.raises(ProviderUnavailableError):
        asyncio.run(verifier.verify(token, platform="web"))
    with pytest.raises(ProviderUnavailableError):
        asyncio.run(verifier.verify(token, platform="web"))
    assert provider.fetches == 2

    provider.available = True
    clock.now += 11
    asyncio.run(verifier.verify(token, platform="web"))
    assert provider.fetches == 3


def test_a_jwks_without_usable_keys_is_unavailable() -> None:
    provider = LocalProvider()
    verifier = _google(provider)

    with pytest.raises(ProviderUnavailableError):
        asyncio.run(verifier.verify(sign(google_claims("web"), kid=KID), platform="web"))


@pytest.mark.parametrize(
    ("max_age", "lifetime"),
    [(None, DEFAULT_CACHE_SECONDS), (5.0, MIN_CACHE_SECONDS), (10**7, MAX_CACHE_SECONDS)],
)
def test_the_cache_lifetime_is_bounded(max_age: float | None, lifetime: float) -> None:
    provider = LocalProvider(KID, max_age_seconds=max_age)
    clock = Clock()
    verifier = _google(provider, clock)
    token = sign(google_claims("web"), kid=KID)
    asyncio.run(verifier.verify(token, platform="web"))

    clock.now += lifetime - 1
    asyncio.run(verifier.verify(token, platform="web"))
    assert provider.fetches == 1
    clock.now += 2
    asyncio.run(verifier.verify(token, platform="web"))
    assert provider.fetches == 2


def _headers(**values: str) -> Message:
    message = Message()
    for name, value in values.items():
        message[name.replace("_", "-")] = value
    return message


@pytest.mark.parametrize(
    ("headers", "lifetime"),
    [
        ({"Cache_Control": "public, max-age=19765, must-revalidate, no-transform"}, 19765.0),
        ({"Cache_Control": "public, max-age=600", "Age": "100"}, 500.0),
        ({"Cache_Control": "max-age=60", "Age": "100"}, 0.0),
        ({"Cache_Control": "no-store"}, 0.0),
        ({"Cache_Control": "private, no-cache"}, 0.0),
        (
            {
                "Date": "Wed, 25 Nov 2026 09:00:00 GMT",
                "Expires": "Wed, 25 Nov 2026 10:00:00 GMT",
            },
            3600.0,
        ),
        ({"Cache_Control": "max-age=600", "Age": "nan"}, 600.0),
        ({"Cache_Control": "max-age=600", "Age": "inf"}, 600.0),
        ({"Expires": "garbage", "Date": "Wed, 25 Nov 2026 09:00:00 GMT"}, None),
        ({}, None),
    ],
)
def test_cache_lifetime_follows_the_response_headers(
    headers: dict[str, str], lifetime: float | None
) -> None:
    assert cache_lifetime(_headers(**headers)) == lifetime


def test_only_rs256_signature_keys_are_read_from_a_jwks() -> None:
    good = public_jwk("good", rsa_key("good"))
    document = {
        "keys": [
            good,
            {**public_jwk("enc", rsa_key("good")), "use": "enc"},
            {**public_jwk("ps", rsa_key("good")), "alg": "PS256"},
            {"kid": "ec", "kty": "EC", "crv": "P-256", "x": "x", "y": "y"},
            {"kid": "broken", "kty": "RSA", "n": "!", "e": "AQAB"},
            "not-a-key",
        ]
    }

    assert set(signing_keys(document)) == {"good"}
    assert signing_keys({"keys": "nope"}) == {}


def test_the_http_fetcher_requires_https() -> None:
    with pytest.raises(ValueError):
        HttpJwksFetcher("http://appleid.apple.com/auth/keys")


# --- provider e-mail and Google `azp` ----------------------------------------------------------


@pytest.mark.parametrize(
    ("verified", "kept"),
    [("true", True), (True, True), ("false", False), (False, False), (None, False)],
)
def test_apple_keeps_the_email_only_when_verified(verified: Any, kept: bool) -> None:
    verifier = _apple(LocalProvider(KID))

    identity = asyncio.run(
        verifier.verify(sign(apple_claims(email_verified=verified), kid=KID), raw_nonce=RAW_NONCE)
    )

    assert identity.email == ("synthetic@privaterelay.appleid.com" if kept else None)


@pytest.mark.parametrize(
    ("verified", "kept"), [(True, True), ("true", True), (False, False), (None, False)]
)
def test_google_keeps_the_email_only_when_verified(verified: Any, kept: bool) -> None:
    verifier = _google(LocalProvider(KID))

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
    verifier = _google(LocalProvider(KID))
    token = sign(google_claims("web", azp=azp), kid=KID)

    if accepted:
        asyncio.run(verifier.verify(token, platform="web"))
    else:
        assert _invalid_reason(verifier.verify(token, platform="web")) == "authorized_party"


# --- single flight ------------------------------------------------------------------------------


class SlowProvider(LocalProvider):
    async def fetch(self) -> JwksResponse:
        await asyncio.sleep(0.01)
        return await super().fetch()


def test_concurrent_requests_fetch_the_keys_once() -> None:
    provider = SlowProvider(KID)
    verifier = _google(provider)
    token = sign(google_claims("web"), kid=KID)

    async def many() -> None:
        await asyncio.gather(*(verifier.verify(token, platform="web") for _ in range(10)))

    asyncio.run(many())

    assert provider.fetches == 1


def test_concurrent_unknown_kids_refetch_once() -> None:
    provider = SlowProvider(KID)
    clock = Clock()
    verifier = _google(provider, clock)
    asyncio.run(verifier.verify(sign(google_claims("web"), kid=KID), platform="web"))
    clock.now += 60

    async def many() -> list[Any]:
        tokens = [sign(google_claims("web"), kid=f"synthetic-unknown-{i}") for i in range(5)]
        return await asyncio.gather(
            *(verifier.verify(token, platform="web") for token in tokens), return_exceptions=True
        )

    results = asyncio.run(many())

    assert all(isinstance(result, ProviderTokenInvalidError) for result in results)
    assert provider.fetches == 2


# --- HTTP fetcher -------------------------------------------------------------------------------


class FakeResponse:
    def __init__(
        self,
        body: bytes,
        *,
        status: int = 200,
        headers: dict[str, str] | None = None,
        url: str = APPLE_JWKS_URL,
    ) -> None:
        self.body = body
        self.status = status
        self.headers = _headers(**{k.replace("-", "_"): v for k, v in (headers or {}).items()})
        self.url = url

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self, size: int) -> bytes:
        return self.body[:size]

    def geturl(self) -> str:
        return self.url


def _fetch_with(monkeypatch: pytest.MonkeyPatch, outcome: Any) -> JwksResponse:
    requested: list[str] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> Any:
        requested.append(request.full_url)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    try:
        return asyncio.run(HttpJwksFetcher(APPLE_JWKS_URL).fetch())
    finally:
        assert requested == [APPLE_JWKS_URL]


def test_the_http_fetcher_reads_the_document_and_its_cache_lifetime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = {"keys": [public_jwk(KID, rsa_key(KID))]}
    response = FakeResponse(
        json.dumps(document).encode(), headers={"Cache-Control": "public, max-age=19765"}
    )

    assert _fetch_with(monkeypatch, response) == JwksResponse(document, 19765.0)


@pytest.mark.parametrize(
    "outcome",
    [
        FakeResponse(b"{}", status=204),
        FakeResponse(b"{" + b" " * (256 * 1024) + b"}"),
        FakeResponse(b"<html>"),
        FakeResponse(b"[1, 2]"),
        FakeResponse(b'{"keys": []}', url="http://appleid.apple.com/auth/keys"),
        urllib.error.URLError("synthetic"),
        http.client.IncompleteRead(b"partial"),
        TimeoutError("synthetic"),
        RecursionError("synthetic"),
    ],
)
def test_the_http_fetcher_maps_every_failure_to_unavailable(
    monkeypatch: pytest.MonkeyPatch, outcome: Any
) -> None:
    with pytest.raises(JwksUnavailable):
        _fetch_with(monkeypatch, outcome)


def test_the_default_key_sources_fetch_the_provider_urls() -> None:
    apple, google = get_apple_jwks().fetcher, get_google_jwks().fetcher

    assert isinstance(apple, HttpJwksFetcher) and apple.url == APPLE_JWKS_URL
    assert isinstance(google, HttpJwksFetcher) and google.url == GOOGLE_JWKS_URL
