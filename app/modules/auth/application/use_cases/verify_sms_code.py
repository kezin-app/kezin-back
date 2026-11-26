import asyncio
import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.sessions import SessionDevice, SessionService
from app.common.exceptions.base import ApplicationError
from app.modules.auth.application.dto import (
    RegistrationRequiredDto,
    SignedInDto,
    SignInResultDto,
)
from app.modules.auth.application.mappers.otp_record_mapper import verified_record
from app.modules.auth.application.operations.resolve_identity_operation import resolve_identity
from app.modules.auth.application.operations.sign_in_account_operation import sign_in_account
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.interfaces.integrations import (
    OtpCodeHasher,
    RegistrationTokenGenerator,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository, UnitOfWork
from app.modules.auth.domain.interfaces.stores import OtpStore, RegistrationTokenStore
from app.modules.auth.domain.rules.otp import OtpPurpose, OtpRecord, phone_tail

logger = logging.getLogger(__name__)


class VerifySmsCodeUseCase:
    """`auth_verify_sms_code` (auth.yaml; BRQ-01 S3.3–S3.4, A8, A9, A19, A22, R5, R7).

    Order (auth.md §2.5): the Redis code record is checked and consumed first, atomically
    (`OtpStore.attempt_code`: constant-time comparison with the HMAC hash, 3 attempts, 5 minutes,
    single use), then PostgreSQL is read and written. A PostgreSQL failure after that leaves the
    code consumed; the client requests a new one.

    A phone identity whose account exists and is not `deleted` signs in through
    `SessionService` (scope from the account status; a deletion-pending account is refused with
    ACCOUNT_DELETION_PENDING; `auth.session.created` is emitted). Any other phone gets a
    (after the stale identity of a deleted or missing account is deleted in the same transaction)
    30-minute single-use registration token, kept in Redis only as a hash (Q-E2-1); no users
    row is created here.
    """

    def __init__(
        self,
        otp_store: OtpStore,
        code_hasher: OtpCodeHasher,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        consent_reader: ConsentStatusReader,
        session_service: SessionService,
        session: AsyncSession,
        registration_tokens: RegistrationTokenStore,
        registration_token_generator: RegistrationTokenGenerator,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._otp = otp_store
        self._hasher = code_hasher
        self._auth = auth_repository
        self._accounts = account_reader
        self._consents = consent_reader
        self._sessions = session_service
        self._session = session
        self._registrations = registration_tokens
        self._registration_tokens = registration_token_generator
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, otp_request_id: UUID, code: str, device: SessionDevice
    ) -> SignInResultDto:
        now = self._clock()
        decision = await self._otp.attempt_code(
            otp_request_id,
            purpose=OtpPurpose.SIGN_IN,
            code_matches=lambda code_hash: self._hasher.matches(code, code_hash),
            now=now,
        )
        record = verified_record(decision, otp_request_id)
        try:
            result = await self._sign_in_or_register(record, device)
            await self._unit_of_work.commit()
        except BaseException as exc:
            if not isinstance(exc, (ApplicationError, asyncio.CancelledError)):
                # The code is spent already (auth.md §2.5); the client requests a new one.
                logger.error(
                    "sms_code_consumed_sign_in_failed otp_request_id=%s phone=%s error=%s",
                    otp_request_id,
                    phone_tail(record.phone),
                    type(exc).__name__,
                )
            await self._rollback_quietly(otp_request_id)
            raise
        return result

    async def _rollback_quietly(self, otp_request_id: UUID) -> None:
        """Roll back without letting a rollback failure hide the original error."""
        try:
            await self._unit_of_work.rollback()
        except BaseException:
            logger.error(
                "sms_code_sign_in_rollback_failed otp_request_id=%s",
                otp_request_id,
                exc_info=True,
            )

    async def _sign_in_or_register(
        self, record: OtpRecord, device: SessionDevice
    ) -> SignInResultDto:
        account = await resolve_identity(
            self._auth,
            self._accounts,
            self._registrations,
            self._registration_tokens,
            provider=AuthIdentityProvider.PHONE,
            subject=record.phone,
            email=None,
            clock=self._clock,
        )
        result: SignInResultDto
        if isinstance(account, RegistrationRequiredDto):
            result = account
        else:
            result = await sign_in_account(
                self._consents, self._sessions, self._session, summary=account, device=device
            )
        if isinstance(result, SignedInDto):
            logger.info(
                "sms_code_signed_in user_id=%s otp_request_id=%s scope=%s",
                result.user_id,
                record.otp_request_id,
                result.session_scope.value,
            )
        else:
            logger.info(
                "sms_code_registration_required otp_request_id=%s phone=%s",
                record.otp_request_id,
                phone_tail(record.phone),
            )
        return result
