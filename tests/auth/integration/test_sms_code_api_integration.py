"""`POST /v1/auth/sms-code` against the stack (story 2-4 I/O matrix).

The SMS provider is the only fake: a recorder bound through `get_sms_provider`.
"""

import asyncio
import logging
from collections.abc import Generator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.common.rate_limit.hashing import IdentifierHasher
from app.core.dependencies import get_sms_provider
from app.modules.auth.api.dependencies import get_otp_store
from app.modules.auth.infrastructure.redis._otp_entries import (
    decode_otp_record,
    otp_device_block_key,
    otp_device_count_key,
    otp_number_block_key,
    otp_number_count_key,
    otp_record_key,
    otp_resend_key,
    to_microseconds,
)
from app.modules.auth.infrastructure.redis.redis_otp_store import RedisOtpStore
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response

pytestmark = pytest.mark.integration

PHONE = "+77010000042"
INSTANCE = "synthetic-instance-0001"
LOGGER = "app.modules.auth.application.operations.send_sms_code_operation"


@dataclass
class RecordingSms:
    sent: list[SmsMessage] = field(default_factory=list)
    fail: bool = False

    async def send(self, message: SmsMessage) -> SmsReceipt:
        if self.fail:
            raise DependencyUnavailableError("sms")
        self.sent.append(message)
        return SmsReceipt(message_id=f"synthetic-{len(self.sent)}")


@pytest.fixture()
def sms(integration_client: TestClient) -> Generator[RecordingSms]:
    recorder = RecordingSms()
    application: Any = integration_client.app
    application.dependency_overrides[get_sms_provider] = lambda: recorder
    yield recorder
    application.dependency_overrides.pop(get_sms_provider, None)


def _request(
    client: TestClient,
    phone: str = PHONE,
    *,
    instance: str | None = INSTANCE,
    language: str = "en",
) -> httpx.Response:
    headers = {"Accept-Language": language}
    if instance is not None:
        headers["X-Client-Instance"] = instance
    return client.post("/v1/auth/sms-code", headers=headers, json={"phone": phone})


def _redis(settings: Any, operation: Any) -> Any:
    async def runner() -> Any:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            return await operation(redis)
        finally:
            await redis.aclose()

    return asyncio.run(runner())


def _hasher(settings: Any) -> IdentifierHasher:
    return IdentifierHasher(settings.auth_identifier_hmac_key)


def _retry_at(response: httpx.Response) -> datetime:
    return datetime.fromisoformat(response.json()["details"]["retry_at"])


def test_first_request_sends_one_sms_and_returns_the_contract_body(
    integration_client: TestClient, integration_settings: Any, sms: RecordingSms
) -> None:
    before = datetime.now(UTC)

    response = _request(integration_client)

    assert response.status_code == 202
    body = response.json()
    assert_matches_contract_schema(body, "AuthSmsCodeResponse")
    sent_at = datetime.fromisoformat(body["expires_at"]) - timedelta(minutes=5)
    assert before - timedelta(seconds=1) <= sent_at <= datetime.now(UTC)
    assert datetime.fromisoformat(body["resend_available_at"]) == sent_at + timedelta(seconds=60)
    assert body["code_length"] == 6
    assert len(sms.sent) == 1
    assert sms.sent[0].phone_number == PHONE
    assert sms.sent[0].text == (
        f"Kezin code: {integration_settings.dev_otp_code}. Do not share it with anyone."
    )
    otp_request_id = UUID(body["otp_request_id"])
    raw = _redis(integration_settings, lambda redis: redis.get(otp_record_key(otp_request_id)))
    record = decode_otp_record(otp_request_id, raw)
    assert (record.purpose.value, record.phone, record.attempts_left) == ("sign_in", PHONE, 3)
    assert record.user_id is None
    assert integration_settings.dev_otp_code not in raw.decode()


def test_resend_within_sixty_seconds_is_too_early(
    integration_client: TestClient, sms: RecordingSms
) -> None:
    first = _request(integration_client)

    second = _request(integration_client)

    assert first.status_code == 202
    assert_error_response(second, status=429, error_code="OTP_RESEND_TOO_EARLY")
    assert _retry_at(second) == datetime.fromisoformat(first.json()["resend_available_at"])
    assert len(sms.sent) == 1


def test_a_sixth_code_per_hour_sends_nothing_and_blocks_the_number(
    integration_client: TestClient, integration_settings: Any, sms: RecordingSms
) -> None:
    phone_hmac = _hasher(integration_settings).digest(PHONE)
    now = datetime.now(UTC)

    async def five_codes_sent(redis: Redis) -> None:
        await redis.zadd(
            otp_number_count_key(phone_hmac),
            {
                f"synthetic-{index}": to_microseconds(now - timedelta(minutes=50 - index * 10))
                for index in range(5)
            },
        )

    _redis(integration_settings, five_codes_sent)

    response = _request(integration_client, language="ru")

    body = assert_error_response(response, status=429, error_code="OTP_NUMBER_LIMIT_REACHED")
    assert body["message"] == "На этот номер отправлено слишком много кодов. Попробуйте позже"
    assert sms.sent == []
    block_ms = _redis(
        integration_settings, lambda redis: redis.get(otp_number_block_key(phone_hmac))
    )
    assert int(block_ms) == to_microseconds(_retry_at(response))
    assert now + timedelta(minutes=59) < _retry_at(response) <= now + timedelta(hours=1, seconds=5)
    again = _request(integration_client, instance="synthetic-instance-0002")
    assert_error_response(again, status=429, error_code="OTP_NUMBER_LIMIT_REACHED")
    assert _retry_at(again) == _retry_at(response)


def test_an_eleventh_device_request_blocks_the_device(
    integration_client: TestClient, integration_settings: Any, sms: RecordingSms
) -> None:
    instance_hmac = _hasher(integration_settings).digest(INSTANCE)
    now = datetime.now(UTC)

    async def ten_requests(redis: Redis) -> None:
        await redis.zadd(
            otp_device_count_key(instance_hmac),
            {
                f"synthetic-{index}": to_microseconds(now - timedelta(minutes=index + 1))
                for index in range(10)
            },
        )

    _redis(integration_settings, ten_requests)

    response = _request(integration_client)

    assert_error_response(response, status=429, error_code="OTP_DEVICE_LIMIT_REACHED")
    assert sms.sent == []
    assert _redis(
        integration_settings, lambda redis: redis.exists(otp_device_block_key(instance_hmac))
    )
    other_device = _request(integration_client, instance="synthetic-instance-0002")
    assert other_device.status_code == 202


def test_a_blocked_number_answers_the_block_end(
    integration_client: TestClient, integration_settings: Any, sms: RecordingSms
) -> None:
    block_end = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=23)
    phone_hmac = _hasher(integration_settings).digest(PHONE)
    _redis(
        integration_settings,
        lambda redis: redis.set(
            otp_number_block_key(phone_hmac), str(to_microseconds(block_end)), ex=3600
        ),
    )

    response = _request(integration_client)

    assert_error_response(response, status=429, error_code="OTP_NUMBER_LIMIT_REACHED")
    assert _retry_at(response) == block_end
    assert sms.sent == []


@pytest.mark.parametrize("phone", ["87011234567", "+7 701 123 45 67", "+07011234567"])
def test_a_bad_number_is_refused_without_sms(
    integration_client: TestClient, sms: RecordingSms, phone: str
) -> None:
    response = _request(integration_client, phone, language="kk")

    body = assert_error_response(response, status=422, error_code="INVALID_PHONE_NUMBER")
    assert body["details"]["type"] == "inline"
    assert body["details"]["field_errors"] == [
        {
            "field_name": "phone",
            "message": "Нөмірді халықаралық форматта енгізіңіз, мысалы +77011234567",
        }
    ]
    assert sms.sent == []


def test_a_missing_body_field_is_a_validation_failure(
    integration_client: TestClient, sms: RecordingSms
) -> None:
    response = integration_client.post(
        "/v1/auth/sms-code", headers={"X-Client-Instance": INSTANCE}, json={"number": PHONE}
    )

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert sms.sent == []


def test_a_request_without_the_instance_header_is_refused(
    integration_client: TestClient, sms: RecordingSms
) -> None:
    response = _request(integration_client, instance=None)

    assert_error_response(response, status=400, error_code="CLIENT_INSTANCE_REQUIRED")
    assert sms.sent == []


@pytest.mark.parametrize("instance", ["", "   "])
def test_a_blank_instance_header_counts_as_missing(
    integration_client: TestClient, sms: RecordingSms, instance: str
) -> None:
    response = _request(integration_client, instance=instance)

    assert_error_response(response, status=400, error_code="CLIENT_INSTANCE_REQUIRED")
    assert sms.sent == []


def test_an_instance_header_of_a_wrong_length_is_a_validation_failure(
    integration_client: TestClient, sms: RecordingSms
) -> None:
    response = _request(integration_client, instance="short")

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert sms.sent == []


def test_a_provider_failure_offers_provider_sign_in_and_keeps_the_counters(
    integration_client: TestClient,
    integration_settings: Any,
    sms: RecordingSms,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sms.fail = True

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        response = _request(integration_client)

    body = assert_error_response(response, status=503, error_code="OTP_DELIVERY_FAILED")
    assert body["details"]["offer"] == "sign_in_with_provider"
    hasher = _hasher(integration_settings)

    async def state(redis: Redis) -> tuple[list[bytes], int, int]:
        return (
            await redis.keys("auth:otp:????????-*"),
            await redis.zcard(otp_number_count_key(hasher.digest(PHONE))),
            await redis.zcard(otp_device_count_key(hasher.digest(INSTANCE))),
        )

    assert _redis(integration_settings, state) == ([], 1, 1)
    assert "sms_code_delivery_failed phone=…0042" in caplog.text
    assert PHONE not in caplog.text
    assert INSTANCE not in caplog.text


def test_a_redis_failure_sends_no_sms(
    integration_client: TestClient,
    integration_settings: Any,
    sms: RecordingSms,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Only the OTP store sees the broken Redis; the guest limit still passes on the real one,
    # so the 503 comes from the store's fail-closed path.
    application: Any = integration_client.app
    broken = Redis.from_url("redis://127.0.0.1:9/0", socket_connect_timeout=0.2)
    application.dependency_overrides[get_otp_store] = lambda: RedisOtpStore(
        broken, IdentifierHasher(integration_settings.auth_identifier_hmac_key)
    )
    try:
        with caplog.at_level(logging.ERROR):
            response = _request(integration_client)
    finally:
        application.dependency_overrides.pop(get_otp_store, None)
        asyncio.run(broken.aclose())

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    assert sms.sent == []
    assert any(
        "'dependency': 'redis'" in record.getMessage() and record.levelno == logging.ERROR
        for record in caplog.records
    )


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("kk", "Kezin коды: {code}. Оны ешкімге айтпаңыз."),
        ("ru", "Код Kezin: {code}. Никому не сообщайте его."),
        ("de", "Код Kezin: {code}. Никому не сообщайте его."),
    ],
)
def test_the_sms_is_in_the_client_language_with_ru_fallback(
    integration_client: TestClient,
    integration_settings: Any,
    sms: RecordingSms,
    language: str,
    text: str,
) -> None:
    response = _request(integration_client, language=language)

    assert response.status_code == 202
    assert sms.sent[0].text == text.format(code=integration_settings.dev_otp_code)


def test_auto_fill_lines_follow_the_text_when_configured(
    integration_client: TestClient,
    integration_settings: Any,
    sms: RecordingSms,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(integration_settings, "sms_autofill_domain", "kezin.example")
    monkeypatch.setattr(integration_settings, "sms_android_app_hash", "SyntheticHash1")
    code = integration_settings.dev_otp_code

    response = _request(integration_client)

    assert response.status_code == 202
    assert sms.sent[0].text.split("\n") == [
        f"Kezin code: {code}. Do not share it with anyone.",
        "SyntheticHash1",
        f"@kezin.example #{code}",
    ]


def test_without_auto_fill_settings_the_sms_is_the_text_only(
    integration_client: TestClient, integration_settings: Any, sms: RecordingSms
) -> None:
    assert integration_settings.sms_autofill_domain == ""
    assert integration_settings.sms_android_app_hash == ""

    _request(integration_client)

    assert "\n" not in sms.sent[0].text


def test_the_instance_value_is_kept_only_as_hmac_keys_with_a_ttl(
    integration_client: TestClient, integration_settings: Any, sms: RecordingSms
) -> None:
    _request(integration_client)

    async def keys(redis: Redis) -> list[tuple[str, int]]:
        names = [key.decode() for key in await redis.keys("*")]
        return [(name, await redis.pttl(name)) for name in names]

    stored = _redis(integration_settings, keys)
    assert stored
    assert all(INSTANCE not in name and PHONE not in name for name, _ in stored)
    assert all(ttl > 0 for _, ttl in stored)
    hasher = _hasher(integration_settings)
    names = {name for name, _ in stored}
    assert otp_resend_key(hasher.digest(PHONE)) in names
    assert f"ratelimit:guest:instance:{hasher.digest(INSTANCE)}" in names
