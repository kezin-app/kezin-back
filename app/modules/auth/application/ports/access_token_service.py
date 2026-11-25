"""Auth implementation of the `AccessTokenService` port (`app/common/contracts/access_tokens.py`).

It is also the validation behind the common HTTP dependency (`app/core/authentication.py`).
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.common.authorization.entities import CachedSessionState, CurrentPrincipal
from app.common.authorization.enums import UserRole
from app.common.authorization.repositories import AccessStateStore
from app.common.authorization.restriction import session_restriction
from app.common.contracts.access_tokens import AccessTokenClaims, AccessTokenService
from app.common.contracts.accounts import AccountReader, AccountSummary
from app.modules.auth.application.token_claims import AccessClaims, parse_access_token_claims
from app.modules.auth.domain.exceptions import (
    AccountDeletionPendingError,
    InvalidTokenError,
    SessionExpiredError,
    SessionRevokedError,
)
from app.modules.auth.domain.repositories import AuthRepository
from app.modules.auth.domain.services import TokenService

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class ValidatedAccess:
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

    Session state and the summary are cached in Redis for `AUTH_ACCESS_STATE_CACHE_TTL_SECONDS`
    (Q-E2-8). A miss reads through the repository and `AccountReader`; a Redis error or a
    malformed entry is `DEPENDENCY_UNAVAILABLE`, never a miss.
    """

    def __init__(
        self,
        *,
        tokens: TokenService,
        repository: AuthRepository,
        account_reader: AccountReader,
        access_state: AccessStateStore,
        clock: Clock = utc_now,
    ) -> None:
        self._tokens = tokens
        self._repository = repository
        self._accounts = account_reader
        self._access_state = access_state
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
        access = await self._validate(token)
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
                status_case_id=account.status_case_id,
            ),
        )

    async def _validate(self, token: str) -> ValidatedAccess:
        claims = parse_access_token_claims(self._tokens.decode_access_token(token))
        cached = await self._access_state.get(
            claims.user_id, claims.session_id, claims.authorization_version
        )
        if cached.session_revoked:
            raise SessionRevokedError()
        session = cached.session or await self._read_session(claims)
        self._check_session(claims, session)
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
        return ValidatedAccess(claims, account)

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

    def _check_session(self, claims: AccessClaims, session: CachedSessionState) -> None:
        if session.user_id != claims.user_id or session.kind != claims.kind.value:
            raise _invalid("session_mismatch")
        if session.revoked:
            raise SessionRevokedError()
        if session.expires_at <= self._clock():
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
