import logging
from collections.abc import Callable
from typing import Literal
from uuid import UUID, uuid4

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.phone_challenge import (
    PhoneChallenge,
    PhoneChallengeDeliveryFailed,
    PhoneChallengeNoPhone,
)
from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.sms import SmsMessage, SmsProvider
from app.modules.auth.application.texts.sms_phone_challenge_text import sms_phone_challenge_text
from app.modules.auth.domain.interfaces.integrations import OtpCodeHasher
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.interfaces.stores import PhoneChallengeStore
from app.modules.auth.domain.rules.otp import OTP_CODE_LENGTH, phone_tail
from app.modules.auth.domain.rules.phone_challenge import (
    PHONE_CHALLENGE_ATTEMPTS,
    PhoneChallengeRecord,
)

logger = logging.getLogger(__name__)

_DEFAULT_LANGUAGE: Literal["ru", "kk", "en"] = "ru"


class SendPhoneChallengeUseCase:
    """`PhoneChallengeService.send_code` (`app/common/contracts/phone_challenge.py`; BRQ-13 A12):
    never commits and writes no PostgreSQL row; the challenge lives in Redis (DEC-C3).

    Reads the phone registered on the account (`PhoneChallengeNoPhone` without one), stores the
    challenge (HMAC of a 6-digit code, 5 attempts, 30 minutes) and sends one SMS in the language
    of the account's owner. The record is stored before the SMS, so a code that reaches the phone
    always has a live record; when the provider fails the record is deleted and
    `PhoneChallengeDeliveryFailed` is raised. A Redis failure is DEPENDENCY_UNAVAILABLE. The code
    is never logged and a phone appears in logs only as its last 4 digits. The sending limits of
    the sign-in code do not apply: a staff member starts a challenge only from a data-subject
    request, and one request has at most one open challenge. `dev_otp_code` replaces the random
    code only in development and test (a startup check of the settings).
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        store: PhoneChallengeStore,
        code_hasher: OtpCodeHasher,
        sms_provider: SmsProvider,
        *,
        code_generator: Callable[[], str],
        dev_otp_code: str | None,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._accounts = account_reader
        self._store = store
        self._code_hasher = code_hasher
        self._sms = sms_provider
        self._code_generator = code_generator
        self._dev_otp_code = dev_otp_code
        self._clock = clock

    async def execute(self, user_id: UUID) -> PhoneChallenge:
        phone = await self._auth.get_phone(user_id)
        if phone is None:
            raise PhoneChallengeNoPhone()
        language = (await self._accounts.get_languages([user_id])).get(user_id, _DEFAULT_LANGUAGE)
        now = self._clock()
        code = self._dev_otp_code or self._code_generator()
        record = PhoneChallengeRecord(
            challenge_id=uuid4(),
            user_id=user_id,
            code_hash=self._code_hasher.hash(code),
            attempts_left=PHONE_CHALLENGE_ATTEMPTS,
            sent_at=now,
        )
        await self._store.save(record, now=now)
        try:
            await self._sms.send(
                SmsMessage(
                    phone_number=phone, text=sms_phone_challenge_text(code, language=language)
                )
            )
        except BaseException as exc:
            # No code is live unless the provider accepted it; an unexpected failure or a
            # cancellation is re-raised unchanged after the cleanup.
            await self._forget_undelivered(record)
            if not isinstance(exc, DependencyUnavailableError):
                raise
            logger.warning(
                "phone_challenge_delivery_failed phone=%s challenge_id=%s",
                phone_tail(phone),
                record.challenge_id,
            )
            raise PhoneChallengeDeliveryFailed() from exc
        logger.info(
            "phone_challenge_sent phone=%s challenge_id=%s code_length=%s",
            phone_tail(phone),
            record.challenge_id,
            OTP_CODE_LENGTH,
        )
        return PhoneChallenge(challenge_id=record.challenge_id, expires_at=record.expires_at)

    async def _forget_undelivered(self, record: PhoneChallengeRecord) -> None:
        """Delete the record of a code that never reached the phone. Should Redis fail here the
        record expires with its TTL and nobody holds its code."""
        try:
            await self._store.delete(record.challenge_id)
        except DependencyUnavailableError:
            logger.error(
                "phone_challenge_record_cleanup_failed challenge_id=%s",
                record.challenge_id,
                exc_info=True,
            )
