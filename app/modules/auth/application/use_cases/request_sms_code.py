from collections.abc import Callable

from app.common.clock import Clock, utc_now
from app.common.integrations.sms import SmsProvider
from app.modules.auth.application.dto import SmsCodeRequestedDto
from app.modules.auth.application.operations.send_sms_code_operation import send_sms_code
from app.modules.auth.domain.interfaces.integrations import OtpCodeHasher
from app.modules.auth.domain.interfaces.stores import OtpStore
from app.modules.auth.domain.rules.otp import OtpPurpose


class RequestSmsCodeUseCase:
    """`auth_request_sms_code` (auth.yaml; BRQ-01 S3.1–S3.2, A7, A10, A11, R7, R8).

    A `sign_in` code for any E.164 number under the shared limits (`send_sms_code`: client
    instance, phone format, limits, exactly one SMS, OTP_DELIVERY_FAILED on a provider failure).
    """

    def __init__(
        self,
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
        self._otp = otp_store
        self._hasher = code_hasher
        self._sms = sms_provider
        self._generate_code = code_generator
        self._dev_otp_code = dev_otp_code
        self._autofill_domain = autofill_domain
        self._android_app_hash = android_app_hash
        self._clock = clock

    async def execute(self, phone: str, client_instance: str | None) -> SmsCodeRequestedDto:
        return await send_sms_code(
            self._otp,
            self._hasher,
            self._sms,
            phone=phone,
            client_instance=client_instance,
            purpose=OtpPurpose.SIGN_IN,
            user_id=None,
            code_generator=self._generate_code,
            dev_otp_code=self._dev_otp_code,
            autofill_domain=self._autofill_domain,
            android_app_hash=self._android_app_hash,
            clock=self._clock,
        )
