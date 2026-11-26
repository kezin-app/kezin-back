"""`POST /v1/auth/sms-code/verify` against the stack (story 2-5 I/O matrix).

Codes are requested through `POST /v1/auth/sms-code` with the dev OTP; the SMS provider is the
only fake. Accounts are seeded into the template `users` table with a phone identity, as the
interim users adapters read them (auth-design.md).
"""

import asyncio
import hashlib
import json
import logging
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.common.contracts.identity import RegistrationTokenInvalid
from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.common.rate_limit.hashing import IdentifierHasher
from app.core.dependencies import get_auth_repository, get_sms_provider
from app.core.outbox.models import OutboxEventModel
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
from app.modules.auth.infrastructure.redis._otp_entries import otp_record_key
from app.modules.auth.infrastructure.redis._registration_entries import registration_key
from app.modules.auth.infrastructure.redis.redis_registration_token_store import (
    RedisRegistrationTokenStore,
)
from app.modules.auth.public.registration_identity_service import (
    AuthRegistrationIdentityService,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import app_profile_fields, auth_headers, run_db_operation

pytestmark = pytest.mark.integration

WRONG_CODE = "999999"
DEVICE = {"platform": "android", "device_label": "Pixel 9"}
APP_VERSION = "1.4.0"
LOGGERS = ("app.modules.auth", "app.common.exceptions")


class _DiscardingSms:
    async def send(self, message: SmsMessage) -> SmsReceipt:
        return SmsReceipt(message_id="synthetic")


class Flow:
    """One phone number and one device going through the SMS sign-in."""

    def __init__(self, client: TestClient, settings: Any) -> None:
        if settings.dev_otp_code is None or settings.dev_otp_code == WRONG_CODE:
            pytest.skip("SMS verify integration tests need DEV_OTP_CODE (not 999999)")
        self.client = client
        self.settings = settings
        self.code: str = settings.dev_otp_code
        self.phone = f"+7701{uuid4().int % 10**7:07d}"
        self.instance = f"synthetic-instance-{uuid4().hex[:16]}"

    def request_code(self) -> UUID:
        response = self.client.post(
            "/v1/auth/sms-code",
            headers={"X-Client-Instance": self.instance},
            json={"phone": self.phone},
        )
        assert response.status_code == 202, response.text
        return UUID(response.json()["otp_request_id"])

    def verify(
        self,
        otp_request_id: UUID,
        code: str | None = None,
        *,
        language: str = "en",
        app_version: str | None = APP_VERSION,
    ) -> httpx.Response:
        headers = {"X-Client-Instance": self.instance, "Accept-Language": language}
        if app_version is not None:
            headers["X-App-Version"] = app_version
        return self.client.post(
            "/v1/auth/sms-code/verify",
            headers=headers,
            json={
                "otp_request_id": str(otp_request_id),
                "code": code or self.code,
                "device": DEVICE,
            },
        )

    def seed_account(self, status: str = "active", *, with_user: bool = True) -> UUID:
        """A phone identity of the flow's number; `with_user=False` leaves it without a users
        row (an account that no longer exists)."""
        user_id = uuid4()

        async def command(session: Any) -> None:
            if with_user:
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
                    provider="phone",
                    subject=self.phone,
                    verified_at=datetime.now(UTC),
                )
            )
            await session.commit()

        run_db_operation(command)
        return user_id

    def redis(self, operation: Any) -> Any:
        async def runner() -> Any:
            redis = Redis.from_url(self.settings.redis_url, decode_responses=False)
            try:
                return await operation(redis)
            finally:
                await redis.aclose()

        return asyncio.run(runner())

    def record_exists(self, otp_request_id: UUID) -> bool:
        return bool(self.redis(lambda redis: redis.exists(otp_record_key(otp_request_id))))


@pytest.fixture()
def flow(integration_client: TestClient, integration_settings: Any) -> Generator[Flow]:
    application: Any = integration_client.app
    application.dependency_overrides[get_sms_provider] = _DiscardingSms
    yield Flow(integration_client, integration_settings)
    application.dependency_overrides.pop(get_sms_provider, None)


def _sessions(user_id: UUID) -> list[AuthSessionModel]:
    async def query(session: Any) -> list[AuthSessionModel]:
        result = await session.execute(
            select(AuthSessionModel).where(AuthSessionModel.user_id == user_id)
        )
        return list(result.scalars().all())

    return run_db_operation(query)


def _created_events(user_id: UUID) -> list[dict[str, Any]]:
    async def query(session: Any) -> list[dict[str, Any]]:
        result = await session.execute(
            select(OutboxEventModel.payload).where(OutboxEventModel.name == "auth.session.created")
        )
        return [dict(payload) for payload in result.scalars() if payload["user_id"] == str(user_id)]

    return run_db_operation(query)


def _phone_owners(phone: str) -> list[UUID]:
    async def query(session: Any) -> list[UUID]:
        result = await session.execute(
            select(AuthIdentityModel.user_id).where(
                AuthIdentityModel.provider == "phone", AuthIdentityModel.subject == phone
            )
        )
        return list(result.scalars().all())

    return run_db_operation(query)


def _assert_nothing_secret_logged(caplog: pytest.LogCaptureFixture, *secrets: str) -> None:
    for secret in secrets:
        assert secret not in caplog.text


# --- matrix ----------------------------------------------------------------------------------


def test_a_known_number_signs_in_with_a_full_session(
    flow: Flow, caplog: pytest.LogCaptureFixture
) -> None:
    user_id = flow.seed_account()
    otp_request_id = flow.request_code()

    with caplog.at_level(logging.INFO):
        response = flow.verify(otp_request_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AuthSignInResponse")
    assert body["outcome"] == "signed_in"
    assert body["user_id"] == str(user_id)
    assert body["session_scope"] == "full"
    assert body["account_restriction"] is None
    assert body["consent_required"] is False
    assert body["tokens"]["token_type"] == "bearer"
    (row,) = _sessions(user_id)
    assert (row.kind, row.platform, row.scope) == ("app", "android", "full")
    assert (row.device_label, row.app_version) == ("Pixel 9", APP_VERSION)
    (event,) = _created_events(user_id)
    assert event["session_id"] == str(row.id)
    assert not flow.record_exists(otp_request_id)
    sessions = flow.client.get(
        "/v1/auth/sessions", headers=auth_headers(body["tokens"]["access_token"])
    )
    assert sessions.status_code == 200
    _assert_nothing_secret_logged(
        caplog, flow.code, flow.phone, body["tokens"]["refresh_token"], flow.instance
    )


def test_a_banned_owner_gets_a_restricted_session_whose_refresh_and_sign_out_work(
    flow: Flow,
) -> None:
    user_id = flow.seed_account(status="banned")

    response = flow.verify(flow.request_code())

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AuthSignInResponse")
    assert body["session_scope"] == "account_restricted"
    assert body["account_restriction"] == {
        "status": "banned",
        "blocked_until": None,
        "status_reason": "Kezin rules were violated",
        "appeal_case_id": None,
    }
    (row,) = _sessions(user_id)
    assert row.scope == "account_restricted"

    refresh = flow.client.post(
        "/v1/auth/refresh", json={"refresh_token": body["tokens"]["refresh_token"]}
    )
    assert refresh.status_code == 200, refresh.text
    assert refresh.json()["session_scope"] == "account_restricted"
    access_token = refresh.json()["tokens"]["access_token"]
    elsewhere = flow.client.get("/v1/users/me/profile", headers=auth_headers(access_token))
    assert_error_response(elsewhere, status=403, error_code="ACCOUNT_BANNED")
    sign_out = flow.client.post(
        "/v1/auth/sign-out", headers=auth_headers(access_token), json={"scope": "this_device"}
    )
    assert sign_out.status_code == 200, sign_out.text
    (row,) = _sessions(user_id)
    assert row.revoke_reason == "sign_out"


def test_a_deletion_pending_account_is_refused_and_the_code_is_spent(flow: Flow) -> None:
    user_id = flow.seed_account(status="deletion_requested")
    otp_request_id = flow.request_code()

    response = flow.verify(otp_request_id)

    body = assert_error_response(response, status=403, error_code="ACCOUNT_DELETION_PENDING")
    assert body["details"]["type"] == "full_screen"
    assert _sessions(user_id) == []
    assert _created_events(user_id) == []
    assert not flow.record_exists(otp_request_id)


@pytest.mark.parametrize("bound", ["none", "deleted_account", "missing_account"])
def test_a_new_number_gets_a_registration_token_that_is_redeemed_once(
    flow: Flow,
    integration_settings: Any,
    integration_session_maker: Any,
    caplog: pytest.LogCaptureFixture,
    bound: str,
) -> None:
    if bound == "deleted_account":
        flow.seed_account(status="deleted")
    elif bound == "missing_account":
        flow.seed_account(with_user=False)
    before = datetime.now(UTC)

    with caplog.at_level(logging.INFO):
        response = flow.verify(flow.request_code())

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AuthSignInResponse")
    assert set(body) == {
        "outcome",
        "registration_token",
        "registration_expires_at",
        "identity_kind",
    }
    assert body["outcome"] == "registration_required"
    assert body["identity_kind"] == "phone"
    token = body["registration_token"]
    assert 32 <= len(token) <= 128
    expires_at = datetime.fromisoformat(body["registration_expires_at"])
    assert before + timedelta(minutes=30) - timedelta(seconds=1) <= expires_at
    assert expires_at <= datetime.now(UTC) + timedelta(minutes=30)
    key = registration_key(hashlib.sha256(token.encode()).hexdigest())
    raw, ttl = flow.redis(lambda redis: asyncio.gather(redis.get(key), redis.pttl(key)))
    assert 1_790_000 < ttl <= 1_800_000
    assert token not in raw.decode()
    stored = json.loads(raw)
    assert (stored["provider"], stored["subject"], stored["phone"], stored["email"]) == (
        "phone",
        flow.phone,
        flow.phone,
        None,
    )
    _assert_nothing_secret_logged(caplog, flow.code, flow.phone, token)

    new_user = uuid4()

    async def redeem_twice_and_bind() -> tuple[Any, BaseException | None]:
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
                second: BaseException | None = None
                try:
                    await service.consume_registration_token(session, token)
                except RegistrationTokenInvalid as exc:
                    second = exc
                # The stale identity of a deleted or missing account is gone, so it binds.
                await service.bind_identity(session, new_user, identity)
                await session.commit()
                return identity, second
        finally:
            await redis.aclose()

    identity, second = asyncio.run(redeem_twice_and_bind())
    assert (identity.provider, identity.phone_e164, identity.email) == ("phone", flow.phone, None)
    assert identity.identity_hash == IdentifierHasher(
        integration_settings.auth_identifier_hmac_key
    ).digest(flow.phone)
    assert _phone_owners(flow.phone) == [new_user]
    assert isinstance(second, RegistrationTokenInvalid)


def test_a_wrong_code_returns_the_attempts_left(flow: Flow) -> None:
    otp_request_id = flow.request_code()

    response = flow.verify(otp_request_id, WRONG_CODE)

    body = assert_error_response(response, status=400, error_code="OTP_CODE_INVALID")
    assert body["details"]["attempts_left"] == 2
    assert body["message"] == "Wrong code. Try again"
    assert body["details"]["field_errors"] == [
        {"field_name": "code", "message": "Wrong code. Try again"}
    ]
    assert flow.record_exists(otp_request_id)

    in_kazakh = flow.verify(otp_request_id, WRONG_CODE, language="kk")

    body = assert_error_response(in_kazakh, status=400, error_code="OTP_CODE_INVALID")
    assert body["details"]["attempts_left"] == 1
    assert body["details"]["field_errors"] == [
        {"field_name": "code", "message": "Код қате. Қайталап көріңіз"}
    ]


def test_the_third_wrong_code_invalidates_it_and_a_correct_code_then_is_not_found(
    flow: Flow,
) -> None:
    flow.seed_account()
    otp_request_id = flow.request_code()

    first = flow.verify(otp_request_id, WRONG_CODE)
    second = flow.verify(otp_request_id, WRONG_CODE)
    third = flow.verify(otp_request_id, WRONG_CODE, language="ru")
    fourth = flow.verify(otp_request_id)

    assert (
        assert_error_response(first, status=400, error_code="OTP_CODE_INVALID")["details"][
            "attempts_left"
        ]
        == 2
    )
    assert (
        assert_error_response(second, status=400, error_code="OTP_CODE_INVALID")["details"][
            "attempts_left"
        ]
        == 1
    )
    invalidated = assert_error_response(third, status=410, error_code="OTP_CODE_INVALIDATED")
    assert invalidated["message"] == "Слишком много неверных попыток. Запросите новый код"
    assert_error_response(fourth, status=404, error_code="OTP_REQUEST_NOT_FOUND")
    assert not flow.record_exists(otp_request_id)


def test_a_code_older_than_five_minutes_is_expired(flow: Flow) -> None:
    otp_request_id = flow.request_code()
    key = otp_record_key(otp_request_id)

    async def age_the_record(redis: Redis) -> None:
        # The record keeps its TTL; only the stored send time moves back past 5 minutes.
        record = json.loads(await redis.get(key))
        record["sent_at"] = (datetime.now(UTC) - timedelta(minutes=5, seconds=1)).isoformat()
        await redis.set(key, json.dumps(record), keepttl=True)

    flow.redis(age_the_record)

    response = flow.verify(otp_request_id)

    assert_error_response(response, status=410, error_code="OTP_CODE_EXPIRED")
    assert not flow.record_exists(otp_request_id)


def test_a_code_used_twice_is_not_found_the_second_time(flow: Flow) -> None:
    flow.seed_account()
    otp_request_id = flow.request_code()

    first = flow.verify(otp_request_id)
    second = flow.verify(otp_request_id)

    assert first.status_code == 200
    assert_error_response(second, status=404, error_code="OTP_REQUEST_NOT_FOUND")


def test_an_unknown_request_id_is_not_found(flow: Flow) -> None:
    response = flow.verify(uuid4())

    assert_error_response(response, status=404, error_code="OTP_REQUEST_NOT_FOUND")


def test_a_code_that_is_not_six_digits_fails_validation(flow: Flow) -> None:
    response = flow.verify(flow.request_code(), "12345")

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


class _DatabaseDownRepository(SqlAlchemyAuthRepository):
    async def find_identity_user_id(self, provider: Any, subject: str) -> UUID | None:
        raise OperationalError("SELECT auth_identities", {}, ConnectionError("synthetic"))


def test_a_database_failure_after_the_code_is_consumed_is_503_and_the_code_stays_spent(
    flow: Flow, caplog: pytest.LogCaptureFixture
) -> None:
    flow.seed_account()
    otp_request_id = flow.request_code()
    application: Any = flow.client.app
    application.dependency_overrides[get_auth_repository] = lambda: _DatabaseDownRepository(
        None  # type: ignore[arg-type]
    )
    try:
        with caplog.at_level(logging.WARNING):
            response = flow.verify(otp_request_id)
    finally:
        application.dependency_overrides.pop(get_auth_repository, None)

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    assert not flow.record_exists(otp_request_id)
    assert any(
        record.levelno == logging.ERROR and "dependency_unavailable" in record.getMessage()
        for record in caplog.records
    )
    retry = flow.verify(otp_request_id)
    assert_error_response(retry, status=404, error_code="OTP_REQUEST_NOT_FOUND")
    _assert_nothing_secret_logged(caplog, flow.code, flow.phone)


@pytest.mark.parametrize("app_version", ["1.4.0" + "0" * 28, None])
def test_an_app_version_that_does_not_fit_or_is_missing_is_stored_as_null(
    flow: Flow, app_version: str | None
) -> None:
    user_id = flow.seed_account()

    response = flow.verify(flow.request_code(), app_version=app_version)

    assert response.status_code == 200, response.text
    (row,) = _sessions(user_id)
    assert row.app_version is None
