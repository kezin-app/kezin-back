"""`POST /v1/auth/apple` and `POST /v1/auth/google` against the stack (story 2-6 I/O matrix).

Provider tokens are signed with locally generated keys served through the verifiers' JWKS port
(`get_apple_jwks` / `get_google_jwks` overridden); no network call is made. Accounts are seeded
into the template `users` table with a provider identity, as the interim users adapters read
them (auth-design.md).
"""

import asyncio
import hashlib
import json
import logging
import time
from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import func, select

from app.common.rate_limit.hashing import IdentifierHasher
from app.core.config import get_settings
from app.modules.auth.api.dependencies import get_apple_jwks, get_google_jwks
from app.modules.auth.infrastructure.integrations._jwks import UNKNOWN_KID_REFETCH_INTERVAL_SECONDS
from app.modules.auth.infrastructure.integrations.cached_jwks import CachedJwks
from app.modules.auth.infrastructure.integrations.opaque_registration_token_generator import (
    OpaqueRegistrationTokenGenerator,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import (
    AuthIdentityModel,
    AuthSessionModel,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.infrastructure.redis._registration_entries import registration_key
from app.modules.auth.infrastructure.redis.redis_registration_token_store import (
    RedisRegistrationTokenStore,
)
from app.modules.auth.public.registration_identity_service import (
    AuthRegistrationIdentityService,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.auth.provider_keys import (
    RAW_NONCE,
    LocalProvider,
    apple_claims,
    google_claims,
    sign,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import app_profile_fields, auth_headers, run_db_operation

pytestmark = pytest.mark.integration

KID = "synthetic-kid-1"
INSTANCE = "synthetic-instance-provider"
APPLE_DEVICE = {"platform": "ios", "device_label": "iPhone 15"}
WEB_DEVICE = {"platform": "web", "device_label": "Chrome on macOS"}


class Providers:
    """The local Apple and Google key servers and one subject per test."""

    def __init__(self, client: TestClient, settings: Any) -> None:
        self.client = client
        self.settings = settings
        self.apple = LocalProvider(KID)
        self.google = LocalProvider(KID)
        # The key caches' monotonic clock, moved by tests that wait out a cache interval.
        self.now = 1000.0
        self.apple_subject = f"001234.synthetic-{uuid4().hex}.0001"
        self.google_subject = str(uuid4().int)[:21]

    def apple_token(self, **claims: Any) -> str:
        kid = claims.pop("kid", KID)
        return sign(apple_claims(sub=self.apple_subject, **claims), kid=kid)

    def google_token(self, platform: str = "web", **claims: Any) -> str:
        kid = claims.pop("kid", KID)
        return sign(google_claims(platform, sub=self.google_subject, **claims), kid=kid)

    def sign_in_with_apple(
        self,
        token: str,
        *,
        nonce: str = RAW_NONCE,
        platform: str | None = "ios",
        device: dict[str, Any] = APPLE_DEVICE,
        language: str = "en",
    ) -> httpx.Response:
        headers = {
            "X-Client-Instance": INSTANCE,
            "Accept-Language": language,
            "X-App-Version": "1.4.0",
        }
        if platform is not None:
            headers["X-Client-Platform"] = platform
        return self.client.post(
            "/v1/auth/apple",
            headers=headers,
            json={"identity_token": token, "nonce": nonce, "device": device},
        )

    def sign_in_with_google(
        self,
        token: str,
        *,
        platform: str | None = "web",
        device: dict[str, Any] = WEB_DEVICE,
        language: str = "en",
    ) -> httpx.Response:
        headers = {"X-Client-Instance": INSTANCE, "Accept-Language": language}
        if platform is not None:
            headers["X-Client-Platform"] = platform
        return self.client.post(
            "/v1/auth/google", headers=headers, json={"id_token": token, "device": device}
        )

    def seed_account(self, provider: str, status: str = "active") -> UUID:
        user_id = uuid4()
        subject = self.apple_subject if provider == "apple" else self.google_subject

        async def command(session: Any) -> None:
            session.add(
                UserModel(
                    **app_profile_fields(),
                    id=user_id,
                    email=f"{user_id.hex}@seed.invalid",
                    role="user",
                    status=status,
                    authorization_version=1,
                    is_verified=True,
                    created_at=datetime.now(UTC),
                )
            )
            session.add(
                AuthIdentityModel(
                    user_id=user_id,
                    provider=provider,
                    subject=subject,
                    verified_at=datetime.now(UTC),
                )
            )
            await session.commit()

        run_db_operation(command)
        return user_id


@pytest.fixture()
def providers(integration_client: TestClient, integration_settings: Any) -> Generator[Providers]:
    providers = Providers(integration_client, integration_settings)
    application: Any = integration_client.app
    apple_keys = CachedJwks("apple", providers.apple, clock=lambda: providers.now)
    google_keys = CachedJwks("google", providers.google, clock=lambda: providers.now)
    application.dependency_overrides[get_apple_jwks] = lambda: apple_keys
    application.dependency_overrides[get_google_jwks] = lambda: google_keys
    yield providers
    application.dependency_overrides.pop(get_apple_jwks, None)
    application.dependency_overrides.pop(get_google_jwks, None)


def _sessions(user_id: UUID) -> list[AuthSessionModel]:
    async def query(session: Any) -> list[AuthSessionModel]:
        result = await session.execute(
            select(AuthSessionModel).where(AuthSessionModel.user_id == user_id)
        )
        return list(result.scalars().all())

    return run_db_operation(query)


def _identity_count(provider: str, subject: str) -> int:
    async def query(session: Any) -> int:
        result = await session.execute(
            select(func.count())
            .select_from(AuthIdentityModel)
            .where(AuthIdentityModel.provider == provider, AuthIdentityModel.subject == subject)
        )
        return int(result.scalar_one())

    return run_db_operation(query)


def _assert_signed_in(response: httpx.Response, user_id: UUID, scope: str = "full") -> dict:
    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AuthSignInResponse")
    assert body["outcome"] == "signed_in"
    assert body["user_id"] == str(user_id)
    assert body["session_scope"] == scope
    return body


# --- matrix ----------------------------------------------------------------------------------


def test_a_linked_apple_identity_signs_in(
    providers: Providers, caplog: pytest.LogCaptureFixture
) -> None:
    user_id = providers.seed_account("apple")
    token = providers.apple_token()

    with caplog.at_level(logging.INFO):
        response = providers.sign_in_with_apple(token)

    body = _assert_signed_in(response, user_id)
    assert body["account_restriction"] is None
    (row,) = _sessions(user_id)
    assert (row.kind, row.platform, row.scope, row.device_label, row.app_version) == (
        "app",
        "ios",
        "full",
        "iPhone 15",
        "1.4.0",
    )
    me = providers.client.get(
        "/v1/auth/sessions", headers=auth_headers(body["tokens"]["access_token"])
    )
    assert me.status_code == 200
    for secret in (token, RAW_NONCE, body["tokens"]["refresh_token"], "privaterelay"):
        assert secret not in caplog.text


def test_an_unknown_apple_identity_gets_a_registration_token_and_the_email_is_stored_on_bind(
    providers: Providers,
    integration_settings: Any,
    integration_session_maker: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    email = f"{uuid4().hex}@privaterelay.appleid.com"

    with caplog.at_level(logging.INFO):
        response = providers.sign_in_with_apple(providers.apple_token(email=email))

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AuthSignInResponse")
    assert body["outcome"] == "registration_required"
    assert body["identity_kind"] == "apple"
    token = body["registration_token"]
    key = registration_key(hashlib.sha256(token.encode()).hexdigest())

    async def stored() -> Any:
        redis = Redis.from_url(integration_settings.redis_url, decode_responses=False)
        try:
            return await redis.get(key)
        finally:
            await redis.aclose()

    entry = json.loads(asyncio.run(stored()))
    assert (entry["provider"], entry["subject"], entry["phone"], entry["email"]) == (
        "apple",
        providers.apple_subject,
        None,
        email,
    )
    assert email not in caplog.text
    assert _identity_count("apple", providers.apple_subject) == 0

    new_user = uuid4()

    async def redeem_and_bind() -> Any:
        redis = Redis.from_url(integration_settings.redis_url, decode_responses=False)
        service = AuthRegistrationIdentityService(
            repository_for=SqlAlchemyAuthRepository,
            tokens=RedisRegistrationTokenStore(redis),
            token_generator=OpaqueRegistrationTokenGenerator(),
            identifiers=IdentifierHasher(integration_settings.auth_identifier_hmac_key),
        )
        try:
            async with integration_session_maker() as session:
                identity = await service.consume_registration_token(session, token)
                await service.bind_identity(session, new_user, identity)
                await session.commit()
                return identity
        finally:
            await redis.aclose()

    identity = asyncio.run(redeem_and_bind())
    assert (identity.provider, identity.phone_e164, identity.email) == ("apple", None, email)

    async def bound(session: Any) -> tuple[UUID, str | None]:
        result = await session.execute(
            select(AuthIdentityModel.user_id, AuthIdentityModel.email).where(
                AuthIdentityModel.provider == "apple",
                AuthIdentityModel.subject == providers.apple_subject,
            )
        )
        return tuple(result.one())  # type: ignore[return-value]

    assert run_db_operation(bound) == (new_user, email)


@pytest.mark.parametrize(
    ("platform", "device"),
    [
        ("android", {"platform": "android", "device_label": "Pixel 9"}),
        ("web", WEB_DEVICE),
        (None, APPLE_DEVICE),
    ],
)
def test_apple_outside_ios_is_refused_before_verification(
    providers: Providers, platform: str | None, device: dict[str, Any]
) -> None:
    user_id = providers.seed_account("apple")

    response = providers.sign_in_with_apple(
        providers.apple_token(), platform=platform, device=device
    )

    body = assert_error_response(
        response, status=403, error_code="PROVIDER_NOT_AVAILABLE_ON_PLATFORM"
    )
    assert body["message"] == "This sign-in method is not available on this device"
    assert providers.apple.fetches == 0
    assert _sessions(user_id) == []


def test_a_nonce_mismatch_is_invalid_and_logged_as_a_warning(
    providers: Providers, caplog: pytest.LogCaptureFixture
) -> None:
    providers.seed_account("apple")
    token = providers.apple_token()

    with caplog.at_level(logging.WARNING):
        response = providers.sign_in_with_apple(token, nonce="synthetic-other-raw-nonce")

    assert_error_response(response, status=400, error_code="PROVIDER_TOKEN_INVALID")
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("PROVIDER_TOKEN_INVALID" in message and "nonce" in message for message in warnings)
    assert token not in caplog.text


def test_google_on_the_web_signs_in_to_the_linked_account_without_a_new_identity(
    providers: Providers,
) -> None:
    user_id = providers.seed_account("google")

    response = providers.sign_in_with_google(providers.google_token("web"))

    _assert_signed_in(response, user_id)
    (row,) = _sessions(user_id)
    assert row.platform == "web"
    assert _identity_count("google", providers.google_subject) == 1


def test_an_unknown_google_identity_gets_a_registration_token(providers: Providers) -> None:
    response = providers.sign_in_with_google(
        providers.google_token("android"),
        platform="android",
        device={"platform": "android", "device_label": None},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AuthSignInResponse")
    assert (body["outcome"], body["identity_kind"]) == ("registration_required", "google")


def test_google_with_the_ios_client_id_on_the_web_is_invalid(providers: Providers) -> None:
    providers.seed_account("google")

    response = providers.sign_in_with_google(providers.google_token("ios"), platform="web")

    assert_error_response(response, status=400, error_code="PROVIDER_TOKEN_INVALID")


@pytest.mark.parametrize("provider", ["apple", "google"])
def test_an_expired_token_is_invalid(providers: Providers, provider: str) -> None:
    providers.seed_account(provider)
    past = {"exp": int(time.time()) - 120, "iat": int(time.time()) - 720}

    if provider == "apple":
        response = providers.sign_in_with_apple(providers.apple_token(**past))
    else:
        response = providers.sign_in_with_google(providers.google_token(**past))

    assert_error_response(response, status=400, error_code="PROVIDER_TOKEN_INVALID")


def test_a_rotated_key_is_fetched_once_then_verified(providers: Providers) -> None:
    user_id = providers.seed_account("google")
    first = providers.sign_in_with_google(providers.google_token())
    assert first.status_code == 200, first.text
    providers.google.publish("synthetic-kid-2")
    # An unknown kid refetches at most once per UNKNOWN_KID_REFETCH_INTERVAL_SECONDS.
    providers.now += UNKNOWN_KID_REFETCH_INTERVAL_SECONDS

    rotated = providers.sign_in_with_google(providers.google_token(kid="synthetic-kid-2"))

    _assert_signed_in(rotated, user_id)
    assert providers.google.fetches == 2


def test_unreachable_keys_with_an_empty_cache_are_503(
    providers: Providers, caplog: pytest.LogCaptureFixture
) -> None:
    providers.seed_account("apple")
    providers.apple.available = False

    with caplog.at_level(logging.WARNING):
        response = providers.sign_in_with_apple(providers.apple_token())

    assert_error_response(response, status=503, error_code="PROVIDER_UNAVAILABLE")
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert any("provider_jwks_unavailable" in message for message in errors)
    assert any("PROVIDER_UNAVAILABLE" in message for message in errors)


@pytest.mark.parametrize("provider", ["apple", "google"])
def test_a_banned_linked_account_gets_a_restricted_session(
    providers: Providers, provider: str
) -> None:
    # Template status `blocked` is read as `banned` by the interim AccountReader (Q-E2-4).
    user_id = providers.seed_account(provider, status="banned")

    if provider == "apple":
        response = providers.sign_in_with_apple(providers.apple_token())
    else:
        response = providers.sign_in_with_google(providers.google_token())

    body = _assert_signed_in(response, user_id, scope="account_restricted")
    assert body["account_restriction"]["status"] == "banned"
    elsewhere = providers.client.get(
        "/v1/users/me/profile", headers=auth_headers(body["tokens"]["access_token"])
    )
    assert_error_response(elsewhere, status=403, error_code="ACCOUNT_BANNED")


def test_a_deletion_pending_linked_account_is_refused(providers: Providers) -> None:
    user_id = providers.seed_account("google", status="deletion_requested")

    response = providers.sign_in_with_google(providers.google_token())

    body = assert_error_response(response, status=403, error_code="ACCOUNT_DELETION_PENDING")
    assert body["details"]["type"] == "full_screen"
    assert _sessions(user_id) == []


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/v1/auth/apple", {"identity_token": "x", "nonce": "short", "device": APPLE_DEVICE}),
        ("/v1/auth/apple", {"identity_token": "", "nonce": RAW_NONCE, "device": APPLE_DEVICE}),
        ("/v1/auth/google", {"id_token": "x" * 8193, "device": WEB_DEVICE}),
        ("/v1/auth/google", {"id_token": "x", "device": WEB_DEVICE, "extra": 1}),
    ],
)
def test_a_request_outside_the_contract_fails_validation(
    providers: Providers, path: str, body: dict[str, Any]
) -> None:
    response = providers.client.post(
        path, headers={"X-Client-Platform": "ios", "X-Client-Instance": INSTANCE}, json=body
    )

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_google_without_a_platform_header_uses_the_device_platform(providers: Providers) -> None:
    user_id = providers.seed_account("google")
    android = {"platform": "android", "device_label": "Pixel 9"}

    response = providers.sign_in_with_google(
        providers.google_token("android"), platform=None, device=android
    )

    _assert_signed_in(response, user_id)
    (row,) = _sessions(user_id)
    assert row.platform == "android"


def test_google_with_a_header_platform_other_than_the_device_is_invalid(
    providers: Providers, caplog: pytest.LogCaptureFixture
) -> None:
    user_id = providers.seed_account("google")

    with caplog.at_level(logging.WARNING):
        response = providers.sign_in_with_google(
            providers.google_token("web"),
            platform="web",
            device={"platform": "android", "device_label": "Pixel 9"},
        )

    assert_error_response(response, status=400, error_code="PROVIDER_TOKEN_INVALID")
    assert "platform_mismatch" in caplog.text
    assert providers.google.fetches == 0
    assert _sessions(user_id) == []


def test_google_without_a_client_id_for_the_platform_is_503_logged_as_a_warning(
    providers: Providers, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(get_settings(), "google_web_client_id", "")

    with caplog.at_level(logging.WARNING):
        response = providers.sign_in_with_google(providers.google_token("web"))

    assert_error_response(response, status=503, error_code="PROVIDER_UNAVAILABLE")
    (record,) = [r for r in caplog.records if "PROVIDER_UNAVAILABLE" in r.getMessage()]
    assert record.levelno == logging.WARNING
    assert "not_configured" in record.getMessage()
    assert providers.google.fetches == 0


MESSAGES = {
    "PROVIDER_NOT_AVAILABLE_ON_PLATFORM": {
        "ru": "Этот способ входа недоступен на этом устройстве",
        "kk": "Бұл кіру тәсілі осы құрылғыда қолжетімсіз",
    },
    "PROVIDER_TOKEN_INVALID": {
        "ru": "Не удалось войти через этот аккаунт. Попробуйте ещё раз",
        "kk": "Бұл аккаунт арқылы кіру мүмкін болмады. Қайталап көріңіз",
    },
    "PROVIDER_UNAVAILABLE": {
        "ru": "Вход через этот сервис временно недоступен. Попробуйте позже или войдите по номеру телефона",
        "kk": "Бұл сервис арқылы кіру уақытша қолжетімсіз. Кейінірек қайталаңыз немесе телефон нөмірі арқылы кіріңіз",
    },
}


@pytest.mark.parametrize("language", ["ru", "kk"])
@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("PROVIDER_NOT_AVAILABLE_ON_PLATFORM", 403),
        ("PROVIDER_TOKEN_INVALID", 400),
        ("PROVIDER_UNAVAILABLE", 503),
    ],
)
def test_the_provider_errors_are_localized(
    providers: Providers, language: str, code: str, status: int
) -> None:
    if code == "PROVIDER_NOT_AVAILABLE_ON_PLATFORM":
        response = providers.sign_in_with_apple(
            providers.apple_token(),
            platform="android",
            device={"platform": "android", "device_label": None},
            language=language,
        )
    elif code == "PROVIDER_TOKEN_INVALID":
        response = providers.sign_in_with_apple(
            providers.apple_token(), nonce="synthetic-other-raw-nonce", language=language
        )
    else:
        providers.google.available = False
        response = providers.sign_in_with_google(providers.google_token(), language=language)

    body = assert_error_response(response, status=status, error_code=code)
    assert body["message"] == MESSAGES[code][language]
