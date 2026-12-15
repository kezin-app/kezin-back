import logging
from datetime import datetime
from typing import NoReturn
from uuid import uuid4

from app.common.authorization.exceptions import AccountBannedError, AccountSuspendedError
from app.common.authorization.restriction import SessionScope
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader, AccountSummary
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.dto import StaffIdentityDto, StaffSignedInDto
from app.modules.auth.application.operations.get_staff_display_name_operation import (
    get_staff_display_name,
)
from app.modules.auth.application.operations.sign_access_token_operation import sign_access_token
from app.modules.auth.domain.entities import AuthSession, StaffCredentials
from app.modules.auth.domain.enums import ClientPlatform, SessionKind
from app.modules.auth.domain.events import (
    session_created_event,
    staff_locked_event,
    staff_signed_in_event,
)
from app.modules.auth.domain.exceptions import (
    StaffAccountDisabledError,
    StaffAccountLockedError,
    StaffCredentialsInvalidError,
)
from app.modules.auth.domain.interfaces.integrations import (
    AccessTokenSigner,
    RefreshTokenGenerator,
    StaffPasswordHasher,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository, UnitOfWork
from app.modules.auth.domain.interfaces.stores import (
    StaffActivityStore,
    UnknownEmailAttemptStore,
)
from app.modules.auth.domain.rules.staff_credentials import normalize_staff_email
from app.modules.auth.domain.rules.staff_sign_in import (
    STAFF_IDLE_TTL,
    FailedAttemptOutcome,
    active_lock_end,
    after_failed_attempt,
)

logger = logging.getLogger(__name__)

STAFF_ROLES = frozenset({"super_admin", "admin", "moderator", "support"})


class SignInStaffUseCase:
    """`admin_auth_sign_in` (auth.yaml; BRQ-13 A16, A17, R11, 4.3; Decisions D-8, D-10, D-32).

    One transaction. Lock order: the credentials row of the e-mail, then the new session row (no
    users row is written, so a suspension committed between the account read and the commit can
    still open one session; the next request validation reads the status again and the access
    token lives 5 minutes). The clock is read once.

    An unknown e-mail, an account without a password and a wrong password all answer
    `STAFF_CREDENTIALS_INVALID` after a bcrypt comparison of the same cost (a dummy hash when
    there is none). A locked row answers `STAFF_ACCOUNT_LOCKED` before the password is checked.
    A wrong password adds one failure; the fifth locks the account for 15 minutes, resets the
    counter, emits `auth.staff.locked` and answers `STAFF_ACCOUNT_LOCKED`. The counter is
    committed before the error is raised. An e-mail without a staff account counts and locks the
    same way in Redis, serialized by its own lock, so no answer shows which e-mails belong to
    staff (A16, D-39); it emits nothing. A disabled account counts failures and locks like any
    other and is named only to its correct password.

    A correct password is then checked against the account: unknown, deleted or deletion-pending
    accounts and accounts whose users role is not a staff role never sign in (generic error);
    suspended and banned ones answer ACCOUNT_SUSPENDED / ACCOUNT_BANNED. On success the counter
    and the lock are cleared, `last_sign_in_at` is set, a `kind = staff` session (platform `web`,
    30 minutes of idle lifetime) is written, `auth:staff_activity:{sid}` is set (a Redis failure
    rolls the sign-in back, fail closed), and `auth.session.created` and `auth.staff.signed_in`
    are emitted with the commit. The refresh token is returned once, for the cookie only.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        person_reader: PersonReader,
        outbox: EventOutbox,
        password_hasher: StaffPasswordHasher,
        access_token_signer: AccessTokenSigner,
        refresh_token_generator: RefreshTokenGenerator,
        activity_store: StaffActivityStore,
        unit_of_work: UnitOfWork,
        unknown_emails: UnknownEmailAttemptStore,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._accounts = account_reader
        self._people = person_reader
        self._outbox = outbox
        self._hasher = password_hasher
        self._tokens = access_token_signer
        self._refresh_tokens = refresh_token_generator
        self._activity = activity_store
        self._unit_of_work = unit_of_work
        self._unknown_emails = unknown_emails
        self._clock = clock

    async def execute(self, email: str, password: str) -> StaffSignedInDto:
        try:
            result = await self._sign_in(normalize_staff_email(email), password)
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        return result

    async def _sign_in(self, email: str, password: str) -> StaffSignedInDto:
        now = self._clock()
        credentials = await self._auth.lock_staff_credentials_by_email(email)
        if credentials is None:
            await self._refuse_unknown(email, password, now)
        lock_end = active_lock_end(credentials, now)
        if lock_end is not None:
            logger.warning("staff_sign_in_refused user_id=%s reason=locked", credentials.user_id)
            raise StaffAccountLockedError(blocked_until=lock_end)
        if not await self._hasher.verify(password, credentials.password_hash):
            await self._fail(credentials, now)
        if credentials.disabled_at is not None:
            logger.warning("staff_sign_in_refused user_id=%s reason=disabled", credentials.user_id)
            raise StaffAccountDisabledError()
        summary = await self._signable_account(credentials)
        return await self._open_session(credentials, summary, now)

    async def _refuse_unknown(self, email: str, password: str, now: datetime) -> NoReturn:
        """The answers of a staff e-mail with a wrong password, for an e-mail without one."""
        await self._auth.lock_unknown_staff_email(email)
        attempts = await self._unknown_emails.get(email) or FailedAttemptOutcome(0, None)
        lock_end = active_lock_end(attempts, now)
        if lock_end is not None:
            logger.warning("staff_sign_in_refused reason=locked_unknown_email")
            raise StaffAccountLockedError(blocked_until=lock_end)
        await self._hasher.verify(password, None)
        outcome = after_failed_attempt(attempts, now)
        await self._unknown_emails.save(email, outcome)
        logger.warning("staff_sign_in_failed reason=unknown_email")
        if outcome.locked_until is None:
            raise StaffCredentialsInvalidError()
        raise StaffAccountLockedError(blocked_until=outcome.locked_until)

    async def _fail(self, credentials: StaffCredentials, now: datetime) -> NoReturn:
        outcome = after_failed_attempt(credentials, now)
        await self._auth.record_staff_sign_in_failure(
            credentials.user_id,
            failed_attempts=outcome.failed_attempts,
            locked_until=outcome.locked_until,
        )
        if outcome.locked_until is None:
            logger.warning(
                "staff_sign_in_failed user_id=%s reason=wrong_password failed_attempts=%s",
                credentials.user_id,
                outcome.failed_attempts,
            )
            await self._unit_of_work.commit()
            raise StaffCredentialsInvalidError()
        await self._outbox.emit(
            staff_locked_event(
                user_id=credentials.user_id, locked_until=outcome.locked_until, at=now
            )
        )
        logger.warning("staff_account_locked user_id=%s", credentials.user_id)
        await self._unit_of_work.commit()
        raise StaffAccountLockedError(blocked_until=outcome.locked_until)

    async def _signable_account(self, credentials: StaffCredentials) -> AccountSummary:
        summary = await self._accounts.get_account_summary(credentials.user_id)
        if (
            summary is None
            or summary.role not in STAFF_ROLES
            or summary.status in ("deleted", "deletion_requested")
        ):
            logger.warning(
                "staff_sign_in_failed user_id=%s reason=account_unavailable", credentials.user_id
            )
            raise StaffCredentialsInvalidError()
        if summary.status == "suspended":
            raise AccountSuspendedError(
                blocked_until=summary.status_until,
                status_reason_code=summary.status_reason_code,
                appeal_case_id=summary.appeal_decision_id,
            )
        if summary.status == "banned":
            raise AccountBannedError(
                blocked_until=summary.status_until,
                status_reason_code=summary.status_reason_code,
                appeal_case_id=summary.appeal_decision_id,
            )
        return summary

    async def _open_session(
        self, credentials: StaffCredentials, summary: AccountSummary, now: datetime
    ) -> StaffSignedInDto:
        display_name = await get_staff_display_name(self._people, credentials)
        if display_name is None:
            raise StaffCredentialsInvalidError()
        refresh_token = self._refresh_tokens.generate()
        idle_expires_at = now + STAFF_IDLE_TTL
        auth_session = AuthSession(
            id=uuid4(),
            user_id=credentials.user_id,
            kind=SessionKind.STAFF.value,
            platform=ClientPlatform.WEB.value,
            scope=SessionScope.FULL.value,
            device_label=None,
            app_version=None,
            refresh_token_hash=self._refresh_tokens.hash(refresh_token),
            previous_refresh_token_hash=None,
            created_at=now,
            last_active_at=now,
            expires_at=idle_expires_at,
        )
        await self._auth.record_staff_sign_in_success(credentials.user_id, signed_in_at=now)
        await self._auth.add_session(auth_session)
        await self._activity.record(auth_session.id, at=now)
        await self._outbox.emit(session_created_event(auth_session))
        await self._outbox.emit(
            staff_signed_in_event(
                user_id=credentials.user_id,
                session_id=auth_session.id,
                is_emergency=credentials.is_emergency,
                at=now,
            )
        )
        access = sign_access_token(
            self._tokens,
            summary=summary,
            session_id=auth_session.id,
            kind=SessionKind.STAFF.value,
            scope=SessionScope.FULL,
        )
        logger.info(
            "staff_signed_in user_id=%s session_id=%s is_emergency=%s",
            credentials.user_id,
            auth_session.id,
            credentials.is_emergency,
        )
        return StaffSignedInDto(
            access_token=access.token,
            refresh_token=refresh_token,
            access_expires_at=access.expires_at,
            idle_expires_at=idle_expires_at,
            staff=StaffIdentityDto(
                user_id=credentials.user_id,
                email=credentials.email,
                display_name=display_name,
                role=summary.role,
                is_emergency=credentials.is_emergency,
            ),
        )
