"""Apple and Google verifiers over locally generated keys, for the provider token tests
(story 2-6)."""

import asyncio
from typing import Any

import pytest

from app.modules.auth.domain.exceptions import ProviderTokenInvalidError
from app.modules.auth.infrastructure.integrations.apple_identity_token_verifier import (
    AppleIdentityTokenVerifier,
)
from app.modules.auth.infrastructure.integrations.cached_jwks import CachedJwks
from app.modules.auth.infrastructure.integrations.google_id_token_verifier import (
    GoogleIdTokenVerifier,
)
from tests.auth.provider_keys import APPLE_BUNDLE_ID, GOOGLE_CLIENT_IDS, LocalProvider

KID = "synthetic-kid-1"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def apple_verifier(
    provider: LocalProvider, clock: Clock | None = None, *, bundle_id: str = APPLE_BUNDLE_ID
) -> AppleIdentityTokenVerifier:
    keys = CachedJwks("apple", provider, clock=clock or Clock())
    return AppleIdentityTokenVerifier(keys, bundle_id=bundle_id)


def google_verifier(
    provider: LocalProvider, clock: Clock | None = None, **client_ids: str
) -> GoogleIdTokenVerifier:
    keys = CachedJwks("google", provider, clock=clock or Clock())
    return GoogleIdTokenVerifier(keys, client_ids=client_ids or GOOGLE_CLIENT_IDS)


def invalid_reason(call: Any) -> str:
    with pytest.raises(ProviderTokenInvalidError) as error:
        asyncio.run(call)
    assert error.value.code == "PROVIDER_TOKEN_INVALID"
    return str(error.value.log_context["reason"])
