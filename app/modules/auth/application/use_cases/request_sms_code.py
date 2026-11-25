from collections.abc import Callable

from app.common.integrations.sms import SmsProvider
from app.modules.auth.application.clock import Clock, utc_now
from app.modules.auth.application.dto import SmsCodeRequestedDto
from app.modules.auth.application.sms_code_sender import SmsCodeSender
from app.modules.auth.domain.otp import OtpPurpose
from app.modules.auth.domain.repositories import OtpStore
from app.modules.auth.domain.services import OtpCodeHasher


class RequestSmsCodeUseCase:
    """`auth_request_sms_code` (auth.yaml; BRQ-01 S3.1–S3.2, A7, A10, A11, R7, R8).

    A `sign_in` code for any E.164 number under the shared limits (`SmsCodeSender`: client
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
        self._sender = SmsCodeSender(
            otp_store,
            code_hasher,
            sms_provider,
            code_generator=code_generator,
            dev_otp_code=dev_otp_code,
            autofill_domain=autofill_domain,
            android_app_hash=android_app_hash,
            clock=clock,
        )

    async def execute(self, phone: str, client_instance: str | None) -> SmsCodeRequestedDto:
        return await self._sender.send(
            phone, client_instance, purpose=OtpPurpose.SIGN_IN, user_id=None
        )
