import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.restriction import SessionScope
from app.common.contracts.accounts import AccountReader
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.sessions import SessionDevice, SessionService
from app.common.exceptions.base import ApplicationError
from app.modules.auth.application.clock import Clock, utc_now
from app.modules.auth.application.dto import (
    RegistrationRequiredDto,
    SessionTokensDto,
    SignedInDto,
    SignInResultDto,
    UnitOfWork,
)
from app.modules.auth.application.sessions import account_restriction_for
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.exceptions import (
    OtpCodeExpiredError,
    OtpCodeInvalidatedError,
    OtpCodeInvalidError,
    OtpRequestNotFoundError,
)
from app.modules.auth.domain.otp import (
    OtpAttemptDecision,
    OtpAttemptOutcome,
    OtpPurpose,
    OtpRecord,
    phone_tail,
)
from app.modules.auth.domain.registration import PendingRegistration
from app.modules.auth.domain.repositories import AuthRepository, OtpStore, RegistrationTokenStore
from app.modules.auth.domain.services import OtpCodeHasher, RegistrationTokenService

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
        registration_token_service: RegistrationTokenService,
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
        self._registration_tokens = registration_token_service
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
        record = _verified_record(decision, otp_request_id)
        try:
            result = await self._sign_in_or_register(record, device)
            await self._unit_of_work.commit()
        except BaseException as exc:
            if not isinstance(exc, ApplicationError):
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
        user_id = await self._auth.find_identity_user_id(AuthIdentityProvider.PHONE, record.phone)
        summary = await self._accounts.get_account_summary(user_id) if user_id is not None else None
        if summary is None or summary.status == "deleted":
            if user_id is not None:
                # The identity of an erased or missing account is stale (auth.md §2.1: the phone
                # can register again); it goes in this transaction, so the token can be bound.
                await self._auth.delete_identity(AuthIdentityProvider.PHONE, record.phone)
            return await self._registration_required(record)
        issued = await self._sessions.issue_session(self._session, summary.user_id, device)
        consent_required = await self._consents.has_pending_consents(summary.user_id)
        logger.info(
            "sms_code_signed_in user_id=%s otp_request_id=%s scope=%s",
            summary.user_id,
            record.otp_request_id,
            issued.session_scope,
        )
        return SignedInDto(
            user_id=summary.user_id,
            tokens=SessionTokensDto(
                access_token=issued.access_token,
                refresh_token=issued.refresh_token,
                access_expires_at=issued.access_expires_at,
                refresh_expires_at=issued.refresh_expires_at,
            ),
            consent_required=consent_required,
            session_scope=SessionScope(issued.session_scope),
            account_restriction=account_restriction_for(summary),
        )

    async def _registration_required(self, record: OtpRecord) -> RegistrationRequiredDto:
        verified_at = self._clock()
        registration = PendingRegistration(
            provider=AuthIdentityProvider.PHONE,
            subject=record.phone,
            phone=record.phone,
            email=None,
            verified_at=verified_at,
        )
        token = self._registration_tokens.generate()
        await self._registrations.save(
            self._registration_tokens.hash(token), registration, now=verified_at
        )
        logger.info(
            "sms_code_registration_required otp_request_id=%s phone=%s",
            record.otp_request_id,
            phone_tail(record.phone),
        )
        return RegistrationRequiredDto(
            registration_token=token,
            registration_expires_at=registration.expires_at,
            identity_kind="phone",
        )


def _verified_record(decision: OtpAttemptDecision, otp_request_id: UUID) -> OtpRecord:
    """The redeemed record, or the error of a failed attempt."""
    outcome = decision.outcome
    if outcome is OtpAttemptOutcome.VERIFIED and decision.record is not None:
        return decision.record
    error: ApplicationError
    if outcome is OtpAttemptOutcome.INVALID and decision.attempts_left is not None:
        error = OtpCodeInvalidError(attempts_left=decision.attempts_left)
    elif outcome is OtpAttemptOutcome.INVALIDATED:
        error = OtpCodeInvalidatedError()
    elif outcome is OtpAttemptOutcome.EXPIRED:
        error = OtpCodeExpiredError()
    else:
        error = OtpRequestNotFoundError()
    error.log_context["otp_request_id"] = str(otp_request_id)
    raise error
