"""Auth implementation of the `AccessTokenService` port (`app/common/contracts/access_tokens.py`).

It is also the validation behind the common HTTP dependency (`app/core/authentication.py`).
"""

import logging
from dataclasses import dataclass

from app.common.authorization.entities import CachedSessionState, CurrentPrincipal, StaffPrincipal
from app.common.authorization.enums import StaffRole, UserRole
from app.common.authorization.exceptions import restricted_session_error
from app.common.authorization.repositories import AccessStateStore
from app.common.authorization.restriction import restricted_session_rejection, session_restriction
from app.common.clock import Clock, utc_now
from app.common.contracts.access_tokens import AccessTokenClaims, AccessTokenService
from app.common.contracts.accounts import AccountReader, AccountSummary
from app.common.exceptions.base import ForbiddenError
from app.modules.auth.application.mappers.access_claims_mapper import (
    AccessClaims,
    parse_access_token_claims,
)
from app.modules.auth.domain.enums import SessionKind
from app.modules.auth.domain.exceptions import (
    AccountDeletionPendingError,
    InvalidTokenError,
    SessionExpiredError,
    SessionIdleExpiredError,
    SessionRevokedError,
)
from app.modules.auth.domain.interfaces.integrations import AccessTokenSigner
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.interfaces.stores import StaffActivityStore
from app.modules.auth.domain.rules.staff_sign_in import is_idle

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _ValidatedAccess:
    claims: AccessClaims
    account: AccountSummary


# A token behind the account's version is the normal outcome of a role or status change.
_EXPECTED_REJECTIONS = frozenset({"authorization_version_behind"})


def _invalid(reason: str) -> InvalidTokenError:
    level = logging.INFO if reason in _EXPECTED_REJECTIONS else logging.WARNING
    logger.log(level, "access_token_rejected reason=%s", reason)
    return InvalidTokenError()


class AuthAccessTokenService(AccessTokenService):
    """Validates an access token against its live session and the account (fail closed).

    Order (story 2-2): signature and expiry -> claim set -> session (`SESSION_REVOKED`,
    `SESSION_EXPIRED`) -> `AccountSummary` cached under `(user_id, ver)` (a `ver` behind the
    current `authorization_version` is `INVALID_TOKEN`, so the client refreshes;
    `deletion_requested` is `ACCOUNT_DELETION_PENDING`; `deleted` or unknown is
    `INVALID_TOKEN`). The restricted-session gate then applies to the returned principal.

    Token kinds are not interchangeable (epic-2 X9, DEC-C10): `authenticate` serves app routes and
    answers FORBIDDEN for a valid `kind = staff` token, `authenticate_staff` serves `/v1/admin`
    routes and answers FORBIDDEN for a valid `kind = app` token or a role outside the four staff
    roles. A `kind = staff` session ends by idleness, not by its row's `expires_at`: its
    `auth:staff_activity:{sid}` key must exist and be younger than 30 minutes
    (`SESSION_IDLE_EXPIRED`), a Redis error or unreadable entry is `DEPENDENCY_UNAVAILABLE`
    (fail closed). Only `authenticate_staff` records activity, and only while the key exists and
    only for a request the staff member made: a background poll of the Web Admin
    (`record_activity=False`) is checked the same way and leaves the key as it is, so an
    unattended tab still idles out (BRQ-13 A16; Decision D-37).

    Session state and the summary are cached in Redis for `AUTH_ACCESS_STATE_CACHE_TTL_SECONDS`
    (Q-E2-8). A miss reads through the repository and `AccountReader`; a Redis error or a
    malformed entry is `DEPENDENCY_UNAVAILABLE`, never a miss.
    """

    def __init__(
        self,
        *,
        tokens: AccessTokenSigner,
        repository: AuthRepository,
        account_reader: AccountReader,
        access_state: AccessStateStore,
        staff_activity: StaffActivityStore,
        clock: Clock = utc_now,
    ) -> None:
        self._tokens = tokens
        self._repository = repository
        self._accounts = account_reader
        self._access_state = access_state
        self._staff_activity = staff_activity
        self._clock = clock

    async def validate(self, token: str) -> AccessTokenClaims:
        access = await self._validate(token)
        claims = access.claims
        return AccessTokenClaims(
            user_id=claims.user_id,
            session_id=claims.session_id,
            kind=claims.kind.value,
            role=access.account.role,
            scope=claims.scope.value,
            status=access.account.status,
            expires_at=claims.expires_at,
        )

    async def authenticate(self, token: str) -> CurrentPrincipal:
        """The principal of a valid token, with its restriction for the gate."""
        access = await self._validate(token, kind=SessionKind.APP)
        claims = access.claims
        account = access.account
        try:
            role = UserRole(account.role)
        except ValueError as exc:
            # Staff roles of the target model have no template route yet (AD-10).
            raise _invalid("role_without_template_routes") from exc
        return CurrentPrincipal(
            user_id=claims.user_id,
            session_id=claims.session_id,
            role=role,
            authorization_version=claims.authorization_version,
            scope=claims.scope,
            restriction=session_restriction(
                scope=claims.scope,
                status=account.status,
                status_until=account.status_until,
                status_reason_code=account.status_reason_code,
                appeal_decision_id=account.appeal_decision_id,
            ),
        )

    async def authenticate_staff(
        self, token: str, *, record_activity: bool = True
    ) -> StaffPrincipal:
        """The principal of a valid staff token. `record_activity` is False for a background
        request: the idle expiry was already checked with the session and is not moved."""
        access = await self._validate(token, kind=SessionKind.STAFF)
        claims = access.claims
        account = access.account
        try:
            role = StaffRole(account.role)
        except ValueError as exc:
            logger.warning("access_token_refused reason=role_not_staff")
            raise ForbiddenError() from exc
        rejection = restricted_session_rejection(
            session_restriction(
                scope=claims.scope,
                status=account.status,
                status_until=account.status_until,
                status_reason_code=account.status_reason_code,
                appeal_decision_id=account.appeal_decision_id,
            )
        )
        if rejection is not None:
            raise restricted_session_error(rejection)
        if record_activity and not await self._staff_activity.touch(
            claims.session_id, at=self._clock()
        ):
            raise SessionIdleExpiredError()
        return StaffPrincipal(
            user_id=claims.user_id,
            session_id=claims.session_id,
            role=role,
            authorization_version=claims.authorization_version,
        )

    async def _validate(self, token: str, *, kind: SessionKind | None = None) -> _ValidatedAccess:
        claims = parse_access_token_claims(self._tokens.decode_access_token(token))
        if kind is not None and claims.kind is not kind:
            # Decided from the signed claims before any Redis or database read (DEC-C10).
            logger.warning("access_token_refused reason=kind_mismatch kind=%s", claims.kind.value)
            raise ForbiddenError()
        cached = await self._access_state.get(
            claims.user_id, claims.session_id, claims.authorization_version
        )
        if cached.session_revoked:
            raise SessionRevokedError()
        session = cached.session or await self._read_session(claims)
        await self._check_session(claims, session)
        if (
            cached.current_version is not None
            and cached.current_version > claims.authorization_version
        ):
            raise _invalid("authorization_version_behind")
        account = cached.account or await self._read_account(claims)
        if account.status == "deletion_requested":
            raise AccountDeletionPendingError(deletion_due_on=account.deletion_due_on)
        if account.status == "deleted":
            raise _invalid("account_deleted")
        if account.role != claims.role:
            raise _invalid("role_changed")
        return _ValidatedAccess(claims, account)

    async def _read_session(self, claims: AccessClaims) -> CachedSessionState:
        row = await self._repository.get_session(claims.session_id)
        if row is None:
            raise _invalid("session_unknown")
        state = CachedSessionState(
            user_id=row.user_id,
            kind=row.kind,
            expires_at=row.expires_at,
            revoked=row.revoked_at is not None,
        )
        await self._access_state.cache_session(claims.session_id, state)
        return state

    async def _check_session(self, claims: AccessClaims, session: CachedSessionState) -> None:
        if session.user_id != claims.user_id or session.kind != claims.kind.value:
            raise _invalid("session_mismatch")
        if session.revoked:
            raise SessionRevokedError()
        now = self._clock()
        if claims.kind is SessionKind.STAFF:
            # The row's `expires_at` is only flushed on refresh; the activity key ends the session.
            last_activity = await self._staff_activity.get(claims.session_id)
            if is_idle(last_activity, now):
                raise SessionIdleExpiredError()
        elif session.expires_at <= now:
            raise SessionExpiredError()

    async def _read_account(self, claims: AccessClaims) -> AccountSummary:
        account = await self._accounts.get_account_summary(claims.user_id)
        if account is None:
            raise _invalid("account_unknown")
        if account.authorization_version > claims.authorization_version:
            # The token predates a role or status change; later tokens fail before the read.
            await self._access_state.set_authorization_version(
                account.user_id, account.authorization_version
            )
            raise _invalid("authorization_version_behind")
        if account.authorization_version < claims.authorization_version:
            raise _invalid("authorization_version_ahead")
        await self._access_state.cache_account(account)
        return account
