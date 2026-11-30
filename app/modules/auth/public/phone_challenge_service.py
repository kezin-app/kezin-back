"""Auth implementation of the `PhoneChallengeService` port
(`app/common/contracts/phone_challenge.py`)."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.phone_challenge import PhoneChallenge, PhoneChallengeService
from app.common.integrations.sms import SmsProvider
from app.modules.auth.application.use_cases.send_phone_challenge import SendPhoneChallengeUseCase
from app.modules.auth.application.use_cases.verify_phone_challenge import (
    VerifyPhoneChallengeUseCase,
)
from app.modules.auth.domain.interfaces.integrations import OtpCodeHasher
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.interfaces.stores import PhoneChallengeStore


class AuthPhoneChallengeService(PhoneChallengeService):
    """Writing port (AD-3): takes the caller's `AsyncSession` and never commits.

    The challenge is in Redis (`auth:phone_challenge:{id}`, DEC-C3), so the session is only read
    (the registered phone, the owner's language). `send_code` runs `SendPhoneChallengeUseCase` and
    `verify` runs `VerifyPhoneChallengeUseCase`; their docstrings state what is stored, sent and
    raised.
    """

    def __init__(
        self,
        *,
        repository_for: Callable[[AsyncSession], AuthRepository],
        account_reader_for: Callable[[AsyncSession], AccountReader],
        store: PhoneChallengeStore,
        code_hasher: OtpCodeHasher,
        sms_provider: SmsProvider,
        code_generator: Callable[[], str],
        dev_otp_code: str | None,
        clock: Clock = utc_now,
    ) -> None:
        self._repository_for = repository_for
        self._account_reader_for = account_reader_for
        self._store = store
        self._code_hasher = code_hasher
        self._sms_provider = sms_provider
        self._code_generator = code_generator
        self._dev_otp_code = dev_otp_code
        self._clock = clock

    async def send_code(self, session: AsyncSession, user_id: UUID) -> PhoneChallenge:
        use_case = SendPhoneChallengeUseCase(
            self._repository_for(session),
            self._account_reader_for(session),
            self._store,
            self._code_hasher,
            self._sms_provider,
            code_generator=self._code_generator,
            dev_otp_code=self._dev_otp_code,
            clock=self._clock,
        )
        return await use_case.execute(user_id)

    async def verify(self, session: AsyncSession, challenge_id: UUID, code: str) -> bool:
        use_case = VerifyPhoneChallengeUseCase(self._store, self._code_hasher, clock=self._clock)
        return await use_case.execute(challenge_id, code)
