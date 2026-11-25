from uuid import UUID

from app.modules.auth.application.dto import SmsCodeRequestedDto
from app.modules.auth.application.sms_code_sender import SmsCodeSender
from app.modules.auth.domain.exceptions import PhoneAlreadyVerifiedError
from app.modules.auth.domain.otp import OtpPurpose
from app.modules.auth.domain.repositories import AuthRepository


class RequestPhoneVerificationCodeUseCase:
    """`auth_request_phone_verification_code` (auth.yaml; BRQ-01 S4.3, A7, A10, A11, R6, R7, R8).

    An account that already has a phone identity is refused with PHONE_ALREADY_VERIFIED.
    Otherwise the code request follows the sign-in rules exactly (`SmsCodeSender`: client
    instance, phone format, the shared number and device limits, one SMS with the sign-in
    text), with a `verify_phone` code that only the caller can redeem.
    """

    def __init__(self, auth_repository: AuthRepository, sender: SmsCodeSender) -> None:
        self._auth = auth_repository
        self._sender = sender

    async def execute(
        self, user_id: UUID, phone: str, client_instance: str | None
    ) -> SmsCodeRequestedDto:
        if await self._auth.get_phone(user_id) is not None:
            raise PhoneAlreadyVerifiedError()
        return await self._sender.send(
            phone, client_instance, purpose=OtpPurpose.VERIFY_PHONE, user_id=user_id
        )
