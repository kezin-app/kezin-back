"""`RequestSmsCodeUseCase` with a fixed clock, an in-memory OTP store and a recording SMS fake.

The in-memory store applies the same domain rule (`decide_code_request`) as the Redis store, so
these tests cover the workflow; `test_redis_otp_store_integration.py` covers the Redis side.
"""

import asyncio
import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from app.common.exceptions.base import (
    ApplicationError,
    DependencyUnavailableError,
    InvalidDependencyStateError,
)
from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.common.localization.service import reset_locale, set_locale
from app.common.responses.error_response import ErrorOffer
from app.modules.auth.application.dto import SmsCodeRequestedDto
from app.modules.auth.application.use_cases.request_sms_code import RequestSmsCodeUseCase
from app.modules.auth.domain.rules.otp import (
    OtpLimitDecision,
    OtpLimitState,
    OtpPurpose,
    OtpRecord,
    OtpRefusal,
    decide_code_request,
)
from app.modules.auth.infrastructure.integrations.hmac_otp_code_hasher import HmacOtpCodeHasher
from app.modules.auth.infrastructure.integrations.secrets_otp_code_generator import (
    generate_otp_code,
)

PHONE = "+77010000042"
OTHER_PHONE = "+77010000043"
INSTANCE = "synthetic-instance-0001"
OTHER_INSTANCE = "synthetic-instance-0002"
CODE = "482913"
OTP_KEY = "synthetic-unit-test-otp-hmac-key-of-32-bytes"
T0 = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
LOGGER = "app.modules.auth.application.operations.send_sms_code_operation"


@dataclass
class Clock:
    now: datetime = T0

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@dataclass
class InMemoryOtpStore:
    records: dict[UUID, OtpRecord] = field(default_factory=dict)
    number_sent: dict[str, list[datetime]] = field(default_factory=dict)
    device_requests: dict[str, list[datetime]] = field(default_factory=dict)
    last_sent: dict[str, datetime] = field(default_factory=dict)
    number_blocks: dict[str, datetime] = field(default_factory=dict)
    device_blocks: dict[str, datetime] = field(default_factory=dict)
    fail: bool = False
    fail_delete: bool = False
    forced_decision: OtpLimitDecision | None = None

    async def reserve_code_request(
        self, record: OtpRecord, *, client_instance: str, now: datetime
    ) -> OtpLimitDecision:
        if self.fail:
            raise DependencyUnavailableError("redis")
        if self.forced_decision is not None:
            return self.forced_decision
        state = OtpLimitState(
            device_blocked_until=self.device_blocks.get(client_instance),
            number_blocked_until=self.number_blocks.get(record.phone),
            last_sent_at=self.last_sent.get(record.phone),
            number_sent_at=list(self.number_sent.get(record.phone, [])),
            device_requested_at=list(self.device_requests.get(client_instance, [])),
        )
        decision = decide_code_request(state, now)
        if decision.accepted:
            self.records[record.otp_request_id] = record
            self.number_sent.setdefault(record.phone, []).append(now)
            self.device_requests.setdefault(client_instance, []).append(now)
            self.last_sent[record.phone] = now
        if decision.block_number_until is not None:
            self.number_blocks[record.phone] = decision.block_number_until
        if decision.block_device_until is not None:
            self.device_blocks[client_instance] = decision.block_device_until
        return decision

    async def delete_code(self, otp_request_id: UUID) -> None:
        if self.fail_delete:
            raise DependencyUnavailableError("redis")
        self.records.pop(otp_request_id, None)


@dataclass
class RecordingSms:
    sent: list[SmsMessage] = field(default_factory=list)
    fail: bool = False
    unexpected: Exception | None = None

    async def send(self, message: SmsMessage) -> SmsReceipt:
        if self.fail:
            raise DependencyUnavailableError("sms")
        if self.unexpected is not None:
            raise self.unexpected
        self.sent.append(message)
        return SmsReceipt(message_id=f"synthetic-{len(self.sent)}")


@dataclass
class Harness:
    store: InMemoryOtpStore
    sms: RecordingSms
    clock: Clock
    use_case: RequestSmsCodeUseCase

    def request(self, phone: str = PHONE, instance: str | None = INSTANCE) -> SmsCodeRequestedDto:
        return asyncio.run(self.use_case.execute(phone, instance))

    def refused(self, phone: str = PHONE, instance: str | None = INSTANCE) -> ApplicationError:
        with pytest.raises(ApplicationError) as exc_info:
            self.request(phone, instance)
        return exc_info.value


def _harness(
    *,
    dev_otp_code: str | None = CODE,
    autofill_domain: str = "",
    android_app_hash: str = "",
) -> Harness:
    store, sms, clock = InMemoryOtpStore(), RecordingSms(), Clock()
    use_case = RequestSmsCodeUseCase(
        store,
        HmacOtpCodeHasher(OTP_KEY),
        sms,
        code_generator=generate_otp_code,
        dev_otp_code=dev_otp_code,
        autofill_domain=autofill_domain,
        android_app_hash=android_app_hash,
        clock=clock,
    )
    return Harness(store, sms, clock, use_case)


@pytest.fixture()
def harness() -> Harness:
    return _harness()


@pytest.fixture()
def locale() -> Iterator[None]:
    token = set_locale("ru")
    yield
    reset_locale(token)


def test_an_accepted_request_sends_one_sms_and_stores_the_code(harness: Harness) -> None:
    result = harness.request()

    assert result.code_length == 6
    assert result.expires_at == T0 + timedelta(minutes=5)
    assert result.resend_available_at == T0 + timedelta(seconds=60)
    assert len(harness.sms.sent) == 1
    assert harness.sms.sent[0].phone_number == PHONE
    assert CODE in harness.sms.sent[0].text
    record = harness.store.records[result.otp_request_id]
    assert record.purpose is OtpPurpose.SIGN_IN
    assert record.phone == PHONE
    assert record.user_id is None
    assert record.attempts_left == 3
    assert record.sent_at == T0
    assert record.code_hash == HmacOtpCodeHasher(OTP_KEY).hash(CODE)
    assert CODE not in record.code_hash


def test_resend_at_fifty_nine_seconds_is_refused_and_at_sixty_accepted(harness: Harness) -> None:
    harness.request()
    harness.clock.advance(seconds=59)

    error = harness.refused()

    assert error.code == "OTP_RESEND_TOO_EARLY"
    assert error.details == {"retry_at": T0 + timedelta(seconds=60)}
    assert len(harness.sms.sent) == 1
    harness.clock.advance(seconds=1)
    harness.request()
    assert len(harness.sms.sent) == 2


def test_a_sixth_code_to_a_number_in_an_hour_sends_nothing_and_blocks_it(
    harness: Harness,
) -> None:
    for index in range(5):
        harness.request(instance=f"{INSTANCE}-{index}")
        harness.clock.advance(minutes=10)

    error = harness.refused(instance=OTHER_INSTANCE)

    assert error.code == "OTP_NUMBER_LIMIT_REACHED"
    blocked_until = harness.clock.now + timedelta(hours=1)
    assert error.details == {"retry_at": blocked_until}
    assert len(harness.sms.sent) == 5
    harness.clock.advance(minutes=30)
    assert harness.refused(instance=OTHER_INSTANCE).details == {"retry_at": blocked_until}
    harness.clock.now = blocked_until
    harness.request(instance=OTHER_INSTANCE)
    assert len(harness.sms.sent) == 6


def test_an_eleventh_request_from_a_device_in_an_hour_blocks_the_device(
    harness: Harness,
) -> None:
    for index in range(10):
        harness.request(phone=f"+7701000{index:04d}")
        harness.clock.advance(minutes=5)

    error = harness.refused(phone=OTHER_PHONE)

    assert error.code == "OTP_DEVICE_LIMIT_REACHED"
    assert error.details == {"retry_at": harness.clock.now + timedelta(hours=1)}
    assert len(harness.sms.sent) == 10
    assert harness.refused(phone="+77019999999").code == "OTP_DEVICE_LIMIT_REACHED"
    harness.request(phone=OTHER_PHONE, instance=OTHER_INSTANCE)


def test_a_bad_number_answers_invalid_phone_number_before_any_limit(harness: Harness) -> None:
    error = harness.refused(phone="87011234567")

    assert error.code == "INVALID_PHONE_NUMBER"
    assert error.details["field_errors"] == [
        {"field_name": "phone", "message": "invalid_phone_number"}
    ]
    assert harness.sms.sent == []
    assert harness.store.device_requests == {}


@pytest.mark.parametrize("instance", [None, ""])
def test_a_request_without_a_client_instance_is_refused(
    harness: Harness, instance: str | None
) -> None:
    error = harness.refused(instance=instance)

    assert error.code == "CLIENT_INSTANCE_REQUIRED"
    assert harness.sms.sent == []
    assert harness.store.records == {}


def test_a_provider_failure_deletes_the_code_and_offers_provider_sign_in(
    harness: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    harness.sms.fail = True

    with caplog.at_level(logging.INFO, logger=LOGGER):
        error = harness.refused()

    assert error.code == "OTP_DELIVERY_FAILED"
    assert error.details == {"offer": ErrorOffer.SIGN_IN_WITH_PROVIDER}
    assert isinstance(error.__cause__, DependencyUnavailableError)
    assert harness.store.records == {}
    assert harness.store.number_sent[PHONE] == [T0]
    assert harness.store.device_requests[INSTANCE] == [T0]
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert [record.getMessage() for record in warnings] == [
        f"sms_code_delivery_failed phone=…0042 otp_request_id={_only_id(warnings[0])}"
        " purpose=sign_in"
    ]


def _only_id(record: logging.LogRecord) -> str:
    return str(record.args[1]) if isinstance(record.args, tuple) else ""


def test_an_unexpected_provider_error_deletes_the_code_and_is_re_raised(
    harness: Harness,
) -> None:
    failure = RuntimeError("synthetic provider defect")
    harness.sms.unexpected = failure

    with pytest.raises(RuntimeError) as exc_info:
        harness.request()

    assert exc_info.value is failure
    assert harness.store.records == {}
    assert harness.store.number_sent[PHONE] == [T0]


def test_a_refusal_without_a_retry_time_is_a_dependency_failure(harness: Harness) -> None:
    harness.store.forced_decision = OtpLimitDecision(OtpRefusal.RESEND_TOO_EARLY, None)

    with pytest.raises(InvalidDependencyStateError):
        harness.request()

    assert harness.sms.sent == []


def test_a_failed_cleanup_after_a_provider_failure_still_answers_delivery_failed(
    harness: Harness,
) -> None:
    harness.sms.fail = True
    harness.store.fail_delete = True

    assert harness.refused().code == "OTP_DELIVERY_FAILED"


def test_a_redis_failure_sends_no_sms(harness: Harness) -> None:
    harness.store.fail = True

    error = harness.refused()

    assert error.code == "DEPENDENCY_UNAVAILABLE"
    assert harness.sms.sent == []


def test_without_a_dev_code_the_code_is_random_six_digits() -> None:
    harness = _harness(dev_otp_code=None)

    harness.request()

    text = harness.sms.sent[0].text
    code = text.split(": ", 1)[1].split(".", 1)[0]
    assert len(code) == 6 and code.isdigit()
    record = next(iter(harness.store.records.values()))
    assert HmacOtpCodeHasher(OTP_KEY).matches(code, record.code_hash)


def test_generated_codes_are_six_digits_with_leading_zeros_kept() -> None:
    codes = {generate_otp_code() for _ in range(2000)}

    assert all(len(code) == 6 and code.isdigit() for code in codes)
    assert any(code.startswith("0") for code in codes)


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("ru", "Код Kezin: 482913. Никому не сообщайте его."),
        ("kk", "Kezin коды: 482913. Оны ешкімге айтпаңыз."),
        ("en", "Kezin code: 482913. Do not share it with anyone."),
    ],
)
def test_the_sms_is_in_the_request_language(harness: Harness, language: str, text: str) -> None:
    token = set_locale(language)
    try:
        harness.request()
    finally:
        reset_locale(token)

    assert harness.sms.sent[0].text == text


def test_auto_fill_lines_follow_the_text_with_the_domain_bound_line_last(locale: None) -> None:
    harness = _harness(autofill_domain="kezin.example", android_app_hash="SyntheticHash1")

    harness.request()

    assert harness.sms.sent[0].text.split("\n") == [
        "Код Kezin: 482913. Никому не сообщайте его.",
        "SyntheticHash1",
        "@kezin.example #482913",
    ]


@pytest.mark.parametrize(
    ("domain", "app_hash", "lines"),
    [
        ("", "", ["Код Kezin: 482913. Никому не сообщайте его."]),
        (
            "kezin.example",
            "",
            ["Код Kezin: 482913. Никому не сообщайте его.", "@kezin.example #482913"],
        ),
        ("", "SyntheticHash1", ["Код Kezin: 482913. Никому не сообщайте его.", "SyntheticHash1"]),
    ],
)
def test_an_empty_auto_fill_setting_leaves_its_line_out(
    locale: None, domain: str, app_hash: str, lines: list[str]
) -> None:
    harness = _harness(autofill_domain=domain, android_app_hash=app_hash)

    harness.request()

    assert harness.sms.sent[0].text.split("\n") == lines


def test_logs_never_hold_the_code_the_full_phone_or_the_instance(
    harness: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        harness.request()
        harness.refused()
        harness.sms.fail = True
        harness.clock.advance(seconds=60)
        harness.refused()

    text = caplog.text + " ".join(str(record.__dict__) for record in caplog.records)
    assert CODE not in text
    assert PHONE not in text
    assert INSTANCE not in text
    assert "…0042" in caplog.text
