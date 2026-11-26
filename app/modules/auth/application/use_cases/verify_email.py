import secrets
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AuthorizationIdentityRepository
from app.common.contracts.sessions import SessionService
from app.modules.auth.application.dto import TokenPairDto
from app.modules.auth.application.mappers.session_device_mapper import session_device
from app.modules.auth.domain.exceptions import (
    AccountNotAvailableError,
    InvalidCredentialsError,
    InvalidLoginRequestError,
    InvalidOtpError,
    LoginRequestAlreadyUsedError,
    OtpExpiredError,
    TooManyAttemptsError,
)
from app.modules.auth.domain.interfaces.integrations import PasswordHasher
from app.modules.auth.domain.interfaces.repositories import UnitOfWork
from app.modules.auth.domain.interfaces.stores import LoginRequestStore


class VerifyEmailUseCase:
    """Template e-mail OTP verification (removed in story 9). The session is opened through
    `SessionService`, so its tokens carry the contract claims and validate everywhere."""

    def __init__(
        self,
        login_request_store: LoginRequestStore,
        user_repository: AuthorizationIdentityRepository,
        session_service: SessionService,
        session: AsyncSession,
        password_hasher: PasswordHasher,
        unit_of_work: UnitOfWork,
        *,
        dev_otp_code: str | None = None,
    ) -> None:
        self._login_requests = login_request_store
        self._users = user_repository
        self._sessions = session_service
        self._session = session
        self._hasher = password_hasher
        self._unit_of_work = unit_of_work
        self._dev_otp_code = dev_otp_code

    async def execute(self, email: str, code: str, login_request_id: str) -> TokenPairDto:
        normalized = email.strip().lower()
        now = datetime.now(UTC)
        try:
            login_request = await self._login_requests.get_login_request(login_request_id)
            if login_request is None:
                raise InvalidLoginRequestError()

            user = await self._users.get_by_id(login_request.user_id)
            if user is None or user.email != normalized:
                raise InvalidCredentialsError(attempts_left=login_request.attempts_left)

            if login_request.consumed_at is not None:
                raise LoginRequestAlreadyUsedError(attempts_left=login_request.attempts_left)
            if login_request.expires_at < now:
                raise OtpExpiredError()
            if login_request.attempts_left <= 0:
                raise TooManyAttemptsError()

            otp_ok = False
            if self._dev_otp_code is not None and len(code) == len(self._dev_otp_code):
                otp_ok = secrets.compare_digest(code, self._dev_otp_code)
            if not otp_ok:
                otp_ok = self._hasher.verify_otp(code, login_request.otp_hash)
            if not otp_ok:
                new_left = login_request.attempts_left - 1
                await self._login_requests.update_login_attempts(login_request_id, new_left)
                if new_left <= 0:
                    await self._unit_of_work.commit()
                    raise TooManyAttemptsError()
                await self._unit_of_work.commit()
                raise InvalidOtpError(attempts_left=new_left)

            await self._login_requests.mark_login_consumed(login_request_id, now)
            if not user.is_verified:
                await self._users.set_verified(user.id, True)
            try:
                issued = await self._sessions.issue_session(
                    self._session, user.id, session_device(login_request)
                )
            except AccountNotAvailableError as exc:
                raise InvalidLoginRequestError() from exc
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise

        return TokenPairDto(access_token=issued.access_token, refresh_token=issued.refresh_token)
