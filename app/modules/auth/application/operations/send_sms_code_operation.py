"""SMS code request shared by the sign-in and the phone verification (BRQ-01 S3.1–S3.2, S4.3,
A7, A10, A11, R7, R8).

Order: `X-Client-Instance` present, phone E.164 (no SMS for a bad number, A7), then the limits
checked and the request recorded atomically in Redis (`OtpStore`; sign-in and phone
verification share the number and device counters, Q-AUTH-2), then exactly one SMS. A Redis
failure is DEPENDENCY_UNAVAILABLE before any SMS. When the provider fails the code record is
deleted and OTP_DELIVERY_FAILED offers Apple / Google (A10); the counters and the resend marker
keep the attempt.

The code comes from `code_generator` (`secrets`), or is `dev_otp_code` when set; settings allow
that only in development and test.
"""

import logging
from collections.abc import Callable
from uuid import UUID, uuid4

from app.common.clock import Clock, utc_now
from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.common.integrations.sms import SmsMessage, SmsProvider
from app.modules.auth.application.dto import SmsCodeRequestedDto
from app.modules.auth.application.texts.sms_otp_text import sms_otp_text
from app.modules.auth.domain.exceptions import (
    ClientInstanceRequiredError,
    InvalidPhoneNumberError,
    OtpDeliveryFailedError,
    OtpDeviceLimitReachedError,
    OtpNumberLimitReachedError,
    OtpResendTooEarlyError,
)
from app.modules.auth.domain.interfaces.integrations import OtpCodeHasher
from app.modules.auth.domain.interfaces.stores import OtpStore
from app.modules.auth.domain.rules.otp import (
    OTP_ATTEMPTS,
    OTP_CODE_LENGTH,
    OTP_RESEND_INTERVAL,
    OtpLimitDecision,
    OtpPurpose,
    OtpRecord,
    OtpRefusal,
    is_e164_phone,
    phone_tail,
)

logger = logging.getLogger(__name__)


async def send_sms_code(
    otp_store: OtpStore,
    code_hasher: OtpCodeHasher,
    sms_provider: SmsProvider,
    *,
    phone: str,
    client_instance: str | None,
    purpose: OtpPurpose,
    user_id: UUID | None,
    code_generator: Callable[[], str],
    dev_otp_code: str | None,
    autofill_domain: str,
    android_app_hash: str,
    clock: Clock = utc_now,
) -> SmsCodeRequestedDto:
    """Send one code for `purpose`; `user_id` is the caller of a `verify_phone` code (only
    that user can redeem it) and None for sign-in."""
    if not client_instance:
        raise ClientInstanceRequiredError()
    if not is_e164_phone(phone):
        raise InvalidPhoneNumberError()
    now = clock()
    code = dev_otp_code or code_generator()
    record = OtpRecord(
        otp_request_id=uuid4(),
        purpose=purpose,
        phone=phone,
        user_id=user_id,
        code_hash=code_hasher.hash(code),
        attempts_left=OTP_ATTEMPTS,
        sent_at=now,
    )
    decision = await otp_store.reserve_code_request(
        record, client_instance=client_instance, now=now
    )
    _raise_refusal(decision, phone)
    text = sms_otp_text(
        code,
        autofill_domain=autofill_domain,
        android_app_hash=android_app_hash,
    )
    try:
        await sms_provider.send(SmsMessage(phone_number=phone, text=text))
    except Exception as exc:
        # No code is live unless the provider accepted it; an unexpected failure is
        # re-raised unchanged after the cleanup.
        await _forget_undelivered(otp_store, record)
        if not isinstance(exc, DependencyUnavailableError):
            raise
        logger.warning(
            "sms_code_delivery_failed phone=%s otp_request_id=%s purpose=%s",
            phone_tail(phone),
            record.otp_request_id,
            purpose.value,
        )
        raise OtpDeliveryFailedError(phone_tail=phone_tail(phone)) from exc
    logger.info(
        "sms_code_sent phone=%s otp_request_id=%s purpose=%s",
        phone_tail(phone),
        record.otp_request_id,
        purpose.value,
    )
    return SmsCodeRequestedDto(
        otp_request_id=record.otp_request_id,
        code_length=OTP_CODE_LENGTH,
        expires_at=record.expires_at,
        resend_available_at=now + OTP_RESEND_INTERVAL,
    )


async def _forget_undelivered(otp_store: OtpStore, record: OtpRecord) -> None:
    """Delete the record of a code that never reached the phone. Should Redis fail here, the
    record expires with its TTL and nobody holds its code; the original failure is still
    what the caller sees."""
    try:
        await otp_store.delete_code(record.otp_request_id)
    except DependencyUnavailableError:
        logger.error(
            "sms_code_record_cleanup_failed otp_request_id=%s",
            record.otp_request_id,
            exc_info=True,
        )


def _raise_refusal(decision: OtpLimitDecision, phone: str) -> None:
    if decision.refusal is None:
        return
    if decision.retry_at is None:
        # A refusal without a retry time is a defect of the stored limit state.
        raise InvalidDependencyStateError("redis")
    log_context = {"phone": phone_tail(phone)}
    error: OtpResendTooEarlyError | OtpNumberLimitReachedError | OtpDeviceLimitReachedError
    if decision.refusal is OtpRefusal.RESEND_TOO_EARLY:
        error = OtpResendTooEarlyError(retry_at=decision.retry_at)
    elif decision.refusal is OtpRefusal.NUMBER_LIMIT_REACHED:
        error = OtpNumberLimitReachedError(retry_at=decision.retry_at)
    else:
        error = OtpDeviceLimitReachedError(retry_at=decision.retry_at)
    error.log_context.update(log_context)
    if decision.block_number_until is not None or decision.block_device_until is not None:
        logger.warning(
            "sms_code_limit_block code=%s phone=%s blocked_until=%s",
            decision.refusal.value,
            phone_tail(phone),
            decision.retry_at.isoformat(),
        )
    raise error
