from collections.abc import Callable
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.integrations.sms import SmsProvider
from app.modules.auth.application.dto import SmsCodeRequestedDto
from app.modules.auth.application.operations.send_sms_code_operation import send_sms_code
from app.modules.auth.domain.exceptions import PhoneAlreadyVerifiedError
from app.modules.auth.domain.interfaces.integrations import OtpCodeHasher
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.interfaces.stores import OtpStore
from app.modules.auth.domain.rules.otp import OtpPurpose


class RequestPhoneVerificationCodeUseCase:
    """`auth_request_phone_verification_code` (auth.yaml; BRQ-01 S4.3, A7, A10, A11, R6, R7, R8).

    An account that already has a phone identity is refused with PHONE_ALREADY_VERIFIED.
    Otherwise the code request follows the sign-in rules exactly (`send_sms_code`: client
    instance, phone format, the shared number and device limits, one SMS with the sign-in
    text), with a `verify_phone` code that only the caller can redeem.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        otp_store: OtpStore,
        code_hasher: OtpCodeHasher,
        sms_provider: SmsProvider,
        *,
        code_generator: Callable[[], str],
        dev_otp_code: str | None,
        autofill_domain: str,
        android_app_hash: str,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._otp = otp_store
        self._hasher = code_hasher
        self._sms = sms_provider
        self._generate_code = code_generator
        self._dev_otp_code = dev_otp_code
        self._autofill_domain = autofill_domain
        self._android_app_hash = android_app_hash
        self._clock = clock

    async def execute(
        self, user_id: UUID, phone: str, client_instance: str | None
    ) -> SmsCodeRequestedDto:
        if await self._auth.get_phone(user_id) is not None:
            raise PhoneAlreadyVerifiedError()
        return await send_sms_code(
            self._otp,
            self._hasher,
            self._sms,
            phone=phone,
            client_instance=client_instance,
            purpose=OtpPurpose.VERIFY_PHONE,
            user_id=user_id,
            code_generator=self._generate_code,
            dev_otp_code=self._dev_otp_code,
            autofill_domain=self._autofill_domain,
            android_app_hash=self._android_app_hash,
            clock=self._clock,
        )
