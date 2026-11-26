"""The JWKS cache (story 2-6), with local keys."""

import asyncio
from typing import Any

import pytest

from app.modules.auth.domain.exceptions import ProviderTokenInvalidError, ProviderUnavailableError
from app.modules.auth.infrastructure.integrations._jwks import (
    DEFAULT_CACHE_SECONDS,
    MAX_CACHE_SECONDS,
    MIN_CACHE_SECONDS,
    JwksResponse,
)
from tests.auth.provider_keys import RAW_NONCE, LocalProvider, apple_claims, google_claims, sign
from tests.auth.provider_verifiers import (
    KID,
    Clock,
    apple_verifier,
    google_verifier,
    invalid_reason,
)


def test_keys_are_fetched_once_while_the_cache_is_valid_and_again_after_it_expires() -> None:
    provider = LocalProvider(KID, max_age_seconds=600)
    clock = Clock()
    verifier = google_verifier(provider, clock)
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
    verifier = google_verifier(provider, clock)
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
    verifier = google_verifier(provider, clock)
    asyncio.run(verifier.verify(sign(google_claims("web"), kid=KID), platform="web"))
    clock.now += 60

    first = sign(google_claims("web"), kid="synthetic-unknown")
    assert invalid_reason(verifier.verify(first, platform="web")) == "kid_unknown"
    assert provider.fetches == 2

    # Within the refetch interval another unknown kid does not reach the provider.
    clock.now += 1
    second = sign(google_claims("web"), kid="synthetic-unknown-2")
    assert invalid_reason(verifier.verify(second, platform="web")) == "kid_unknown"
    assert provider.fetches == 2


def test_unreachable_keys_with_an_empty_cache_are_unavailable() -> None:
    provider = LocalProvider(KID)
    provider.available = False
    verifier = apple_verifier(provider)

    with pytest.raises(ProviderUnavailableError) as error:
        asyncio.run(verifier.verify(sign(apple_claims(), kid=KID), raw_nonce=RAW_NONCE))

    assert error.value.code == "PROVIDER_UNAVAILABLE"
    assert error.value.log_context == {"provider": "apple", "reason": "jwks_unreachable"}


def test_a_valid_cache_is_used_while_the_provider_is_down() -> None:
    provider = LocalProvider(KID, max_age_seconds=600)
    clock = Clock()
    verifier = google_verifier(provider, clock)
    token = sign(google_claims("web"), kid=KID)
    asyncio.run(verifier.verify(token, platform="web"))
    provider.available = False
    clock.now += 300

    identity = asyncio.run(verifier.verify(token, platform="web"))

    assert identity.subject == "109876543210987654321"


def test_an_expired_cache_with_the_provider_down_is_unavailable_and_backs_off() -> None:
    provider = LocalProvider(KID, max_age_seconds=600)
    clock = Clock()
    verifier = google_verifier(provider, clock)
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
    verifier = google_verifier(provider)

    with pytest.raises(ProviderUnavailableError):
        asyncio.run(verifier.verify(sign(google_claims("web"), kid=KID), platform="web"))


@pytest.mark.parametrize(
    ("max_age", "lifetime"),
    [(None, DEFAULT_CACHE_SECONDS), (5.0, MIN_CACHE_SECONDS), (10**7, MAX_CACHE_SECONDS)],
)
def test_the_cache_lifetime_is_bounded(max_age: float | None, lifetime: float) -> None:
    provider = LocalProvider(KID, max_age_seconds=max_age)
    clock = Clock()
    verifier = google_verifier(provider, clock)
    token = sign(google_claims("web"), kid=KID)
    asyncio.run(verifier.verify(token, platform="web"))

    clock.now += lifetime - 1
    asyncio.run(verifier.verify(token, platform="web"))
    assert provider.fetches == 1
    clock.now += 2
    asyncio.run(verifier.verify(token, platform="web"))
    assert provider.fetches == 2


class SlowProvider(LocalProvider):
    async def fetch(self) -> JwksResponse:
        await asyncio.sleep(0.01)
        return await super().fetch()


def test_concurrent_requests_fetch_the_keys_once() -> None:
    provider = SlowProvider(KID)
    verifier = google_verifier(provider)
    token = sign(google_claims("web"), kid=KID)

    async def many() -> None:
        await asyncio.gather(*(verifier.verify(token, platform="web") for _ in range(10)))

    asyncio.run(many())

    assert provider.fetches == 1


def test_concurrent_unknown_kids_refetch_once() -> None:
    provider = SlowProvider(KID)
    clock = Clock()
    verifier = google_verifier(provider, clock)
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
