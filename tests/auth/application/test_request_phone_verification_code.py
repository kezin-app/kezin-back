"""`RequestPhoneVerificationCodeUseCase` with in-memory doubles (story 2-7).

The stack-level matrix is in
`tests/auth/integration/test_phone_verification_api_integration.py`.
"""

import logging

import pytest

from app.modules.auth.domain.exceptions import PhoneAlreadyVerifiedError
from app.modules.auth.domain.rules.otp import OtpPurpose
from tests.auth.phone_verification_harness import INSTANCE, PHONE, Harness, SmsSpy, run_async

SENDER_LOGGER = "app.modules.auth.application.operations.send_sms_code_operation"


@run_async
async def test_a_code_request_sends_a_verify_phone_code_bound_to_the_caller() -> None:
    harness = Harness()

    result = await harness.request().execute(harness.caller, PHONE, INSTANCE)

    (record,) = harness.otp.reserved
    assert (record.purpose, record.user_id, record.phone) == (
        OtpPurpose.VERIFY_PHONE,
        harness.caller,
        PHONE,
    )
    assert result.otp_request_id == record.otp_request_id
    assert [message.phone_number for message in harness.sms.sent] == [PHONE]


@run_async
async def test_a_code_request_of_an_account_with_a_phone_is_refused_without_an_sms() -> None:
    harness = Harness()
    harness.bind(harness.caller, "phone", "+77010000099")

    with pytest.raises(PhoneAlreadyVerifiedError):
        await harness.request().execute(harness.caller, PHONE, INSTANCE)

    assert harness.otp.reserved == []
    assert harness.sms.sent == []


@run_async
async def test_an_undelivered_verification_code_is_deleted_and_logged_with_its_purpose(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness(sms=SmsSpy(fail=True))

    with caplog.at_level(logging.WARNING, logger=SENDER_LOGGER):
        with pytest.raises(Exception) as raised:
            await harness.request().execute(harness.caller, PHONE, INSTANCE)

    assert getattr(raised.value, "code", None) == "OTP_DELIVERY_FAILED"
    assert harness.otp.records == {}
    assert "sms_code_delivery_failed" in caplog.text
    assert "purpose=verify_phone" in caplog.text
    assert PHONE not in caplog.text
