import logging

from app.common.clock import Clock, utc_now
from app.modules.auth.domain.exceptions import PasswordTooWeakError, SetupTokenInvalidError
from app.modules.auth.domain.interfaces.integrations import (
    CommonPasswordProvider,
    SetupTokenGenerator,
    StaffPasswordHasher,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository, UnitOfWork
from app.modules.auth.domain.rules.staff_sign_in import is_acceptable_password

logger = logging.getLogger(__name__)


class SetUpStaffPasswordUseCase:
    """`admin_auth_set_up_password` (auth.yaml; BRQ-13 4.3, R11; Decisions D-10, D-33).

    One transaction. The row is found by the SHA-256 of the setup token and locked. An unknown,
    used, replaced or expired link (`setup_token_expires_at` at or before now) answers
    `SETUP_TOKEN_INVALID`. A password under 12 characters, over 72 bytes, blank, of an obviously
    common shape or on the common and breached list answers `PASSWORD_TOO_WEAK` and leaves the
    link usable (D-39; the check is offline). Otherwise the bcrypt hash is
    stored, the link is voided and the failed-attempt counter and the lock are cleared; no session
    is opened (the member signs in). A disabled account stays disabled. The clock is read once.
    The password and the token are never logged.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        setup_tokens: SetupTokenGenerator,
        password_hasher: StaffPasswordHasher,
        common_passwords: CommonPasswordProvider,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._setup_tokens = setup_tokens
        self._hasher = password_hasher
        self._common_passwords = common_passwords
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, setup_token: str, password: str) -> None:
        now = self._clock()
        try:
            credentials = await self._auth.lock_staff_credentials_by_setup_token_hash(
                self._setup_tokens.hash(setup_token)
            )
            if (
                credentials is None
                or credentials.setup_token_expires_at is None
                or credentials.setup_token_expires_at <= now
            ):
                raise SetupTokenInvalidError()
            if not is_acceptable_password(
                password, is_common=self._common_passwords.is_common(password)
            ):
                raise PasswordTooWeakError()
            user_id = credentials.user_id
            await self._auth.set_staff_password(
                user_id,
                password_hash=await self._hasher.hash(password),
                password_set_at=now,
            )
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        logger.info("staff_password_set user_id=%s", user_id)
