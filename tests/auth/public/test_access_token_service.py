import asyncio
import logging
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import pytest

from app.common.authorization.entities import (
    CachedAccessState,
    CachedSessionState,
    CurrentPrincipal,
    StaffPrincipal,
)
from app.common.authorization.enums import StaffRole, UserRole
from app.common.authorization.exceptions import AccountBannedError, AccountSuspendedError
from app.common.authorization.restriction import RestrictionKind, SessionRestriction, SessionScope
from app.common.contracts.access_tokens import AccessTokenClaims
from app.common.exceptions.base import (
    DependencyUnavailableError,
    ForbiddenError,
    InvalidDependencyStateError,
)
from app.modules.auth.domain.exceptions import (
    AccountDeletionPendingError,
    InvalidTokenError,
    SessionExpiredError,
    SessionIdleExpiredError,
    SessionRevokedError,
    TokenExpiredError,
)
from app.modules.auth.domain.interfaces.integrations import AccessTokenPayload
from app.modules.auth.public.access_token_service import AuthAccessTokenService
from tests.access_state import AccessStateStoreSpy
from tests.auth.fakes import (
    JWT_ALGORITHM,
    JWT_SECRET,
    AccountReaderStub,
    InMemoryAuthRepository,
    StaffActivityStoreSpy,
    access_token_signer,
    account,
    auth_session,
)

SERVICE_LOGGER = "app.modules.auth.public.access_token_service"
STATUS_UNTIL = datetime(2026, 12, 31, 18, 0, tzinfo=UTC)
CASE_ID = UUID("8f0b8a51-3c1e-4a53-9a8e-0d6a8f8b3c21")


class World:
    def __init__(
        self,
        *,
        status: str = "active",
        role: str = "user",
        version: int = 1,
        scope: str = "full",
        kind: str = "app",
        **account_fields: object,
    ) -> None:
        self.kind = kind
        self.user_id = uuid4()
        self.account = account(
            self.user_id, role=role, status=status, version=version, **account_fields
        )
        self.session = auth_session(self.user_id, scope=scope, kind=kind)
        self.repository = InMemoryAuthRepository(self.session)
        self.accounts = AccountReaderStub(self.account)
        self.access_state = AccessStateStoreSpy()
        self.activity = StaffActivityStoreSpy()
        self.service = AuthAccessTokenService(
            tokens=access_token_signer(),
            repository=self.repository,
            account_reader=self.accounts,
            access_state=self.access_state,
            staff_activity=self.activity,
        )

    def token(
        self, *, scope: str = "full", version: int | None = None, role: str | None = None
    ) -> str:
        return (
            access_token_signer()
            .create_access_token(
                AccessTokenPayload(
                    user_id=self.user_id,
                    session_id=self.session.id,
                    kind=self.kind,
                    role=role or self.account.role,
                    scope=scope,
                    authorization_version=(
                        self.account.authorization_version if version is None else version
                    ),
                )
            )
            .token
        )

    def authenticate(self, token: str) -> CurrentPrincipal:
        return asyncio.run(self.service.authenticate(token))

    def validate(self, token: str) -> AccessTokenClaims:
        return asyncio.run(self.service.validate(token))

    def authenticate_staff(self, token: str, *, record_activity: bool = True) -> StaffPrincipal:
        return asyncio.run(self.service.authenticate_staff(token, record_activity=record_activity))


def _forged(**claims: object) -> str:
    return jwt.encode(claims, JWT_SECRET, algorithm=JWT_ALGORITHM)


# --- valid tokens ---------------------------------------------------------------------------


def test_active_user_with_a_full_scope_token_is_an_unrestricted_principal() -> None:
    world = World()

    principal = world.authenticate(world.token())

    assert principal == CurrentPrincipal(
        world.user_id, world.session.id, UserRole.USER, 1, scope=SessionScope.FULL
    )
    assert principal.is_restricted is False


def test_validate_returns_the_port_claims_with_the_account_status() -> None:
    world = World(status="banned", scope="account_restricted")

    claims = world.validate(world.token(scope="account_restricted"))

    assert claims.user_id == world.user_id
    assert claims.session_id == world.session.id
    assert claims.kind == "app"
    assert claims.role == "user"
    assert claims.scope == "account_restricted"
    assert claims.status == "banned"
    assert claims.expires_at > datetime.now(UTC)


@pytest.mark.parametrize("scope", ["full", "account_restricted"])
@pytest.mark.parametrize(
    ("status", "kind"),
    [("suspended", RestrictionKind.SUSPENDED), ("banned", RestrictionKind.BANNED)],
)
def test_restriction_comes_from_the_account_summary(
    scope: str, status: str, kind: RestrictionKind
) -> None:
    world = World(
        status=status, scope=scope, status_until=STATUS_UNTIL, reason="spam", case_id=CASE_ID
    )

    principal = world.authenticate(world.token(scope=scope))

    assert principal.scope is SessionScope(scope)
    assert principal.restriction == SessionRestriction(kind, STATUS_UNTIL, "spam", CASE_ID)


def test_restricted_scope_of_an_active_account_stays_restricted() -> None:
    world = World(scope="account_restricted")

    principal = world.authenticate(world.token(scope="account_restricted"))

    assert principal.restriction == SessionRestriction(kind=None)


# --- cache ----------------------------------------------------------------------------------


def test_a_miss_reads_through_and_caches_the_session_and_the_account() -> None:
    world = World(version=4)

    world.authenticate(world.token())

    assert world.repository.reads == [world.session.id]
    assert world.accounts.reads == [world.user_id]
    assert world.access_state.sessions[world.session.id] == CachedSessionState(
        world.user_id, "app", world.session.expires_at, False
    )
    assert world.access_state.accounts[(world.user_id, 4)] == world.account
    assert world.access_state.versions_by_user[world.user_id] == 4


def test_a_hit_reads_neither_the_database_nor_the_account_reader() -> None:
    world = World()
    token = world.token()
    world.authenticate(token)
    world.repository.reads.clear()
    world.accounts.reads.clear()

    world.authenticate(token)

    assert world.repository.reads == []
    assert world.accounts.reads == []


@pytest.mark.parametrize(
    "error", [DependencyUnavailableError("redis"), InvalidDependencyStateError("redis")]
)
def test_a_cache_failure_is_a_failure_not_a_miss(error: Exception) -> None:
    world = World()

    async def failing_get(user_id: UUID, session_id: UUID, version: int) -> CachedAccessState:
        raise error

    world.access_state.get = failing_get  # type: ignore[method-assign]

    with pytest.raises(type(error)):
        world.authenticate(world.token())
    assert world.repository.reads == []
    assert world.accounts.reads == []


# --- session --------------------------------------------------------------------------------


def test_revoked_session_is_session_revoked() -> None:
    world = World()
    world.repository.sessions[world.session.id] = replace(
        world.session, revoked_at=datetime.now(UTC)
    )

    with pytest.raises(SessionRevokedError):
        world.authenticate(world.token())


def test_expired_session_is_session_expired() -> None:
    world = World()
    world.repository.sessions[world.session.id] = replace(
        world.session, expires_at=datetime.now(UTC) - timedelta(seconds=1)
    )

    with pytest.raises(SessionExpiredError):
        world.authenticate(world.token())


def test_cached_revoked_session_is_session_revoked_without_a_database_read() -> None:
    world = World()
    world.access_state.sessions[world.session.id] = CachedSessionState(
        world.user_id, "app", world.session.expires_at, True
    )

    with pytest.raises(SessionRevokedError):
        world.authenticate(world.token())
    assert world.repository.reads == []


def test_tombstone_answers_session_revoked_without_a_database_read() -> None:
    world = World()
    asyncio.run(world.access_state.mark_sessions_revoked([world.session.id]))

    with pytest.raises(SessionRevokedError):
        world.authenticate(world.token())
    assert world.repository.reads == []


def test_read_through_never_replaces_a_tombstone_written_after_the_row_was_read() -> None:
    """A request read the row (active) before the revocation and caches it afterwards."""
    world = World()
    row = world.session
    asyncio.run(world.access_state.mark_sessions_revoked([row.id]))

    asyncio.run(
        world.access_state.cache_session(
            row.id, CachedSessionState(world.user_id, "app", row.expires_at, False)
        )
    )

    with pytest.raises(SessionRevokedError):
        world.authenticate(world.token())


def test_version_behind_is_logged_at_info_and_other_rejections_at_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=SERVICE_LOGGER)
    world = World(version=3)
    with pytest.raises(InvalidTokenError):
        world.authenticate(world.token(version=2))
    with pytest.raises(InvalidTokenError):
        world.authenticate(world.token(version=4))

    levels = {
        record.getMessage(): record.levelno
        for record in caplog.records
        if record.name == SERVICE_LOGGER
    }
    assert levels == {
        "access_token_rejected reason=authorization_version_behind": logging.INFO,
        "access_token_rejected reason=authorization_version_ahead": logging.WARNING,
    }


@pytest.mark.parametrize("defect", ["unknown", "other_user", "other_kind"])
def test_session_that_does_not_match_the_token_is_an_invalid_token(
    caplog: pytest.LogCaptureFixture, defect: str
) -> None:
    caplog.set_level(logging.WARNING, logger=SERVICE_LOGGER)
    world = World()
    if defect == "unknown":
        world.repository.sessions.clear()
    elif defect == "other_user":
        world.repository.sessions[world.session.id] = replace(world.session, user_id=uuid4())
    else:
        world.repository.sessions[world.session.id] = replace(world.session, kind="staff")

    with pytest.raises(InvalidTokenError):
        world.authenticate(world.token())
    assert world.accounts.reads == []


# --- account --------------------------------------------------------------------------------


def test_token_version_behind_the_account_is_invalid_and_remembered() -> None:
    world = World(version=3)

    with pytest.raises(InvalidTokenError):
        world.authenticate(world.token(version=2))
    assert world.access_state.versions_by_user[world.user_id] == 3

    world.accounts.reads.clear()
    with pytest.raises(InvalidTokenError):
        world.authenticate(world.token(version=2))
    assert world.accounts.reads == []


def test_cached_newer_version_rejects_an_old_token_even_with_its_summary_cached() -> None:
    world = World(version=2)
    world.access_state.accounts[(world.user_id, 2)] = world.account
    world.access_state.versions_by_user[world.user_id] = 3

    with pytest.raises(InvalidTokenError):
        world.authenticate(world.token(version=2))


def test_token_version_ahead_of_the_account_is_invalid() -> None:
    world = World(version=1)

    with pytest.raises(InvalidTokenError):
        world.authenticate(world.token(version=2))


def test_role_that_differs_from_the_account_is_invalid() -> None:
    world = World(role="user")

    with pytest.raises(InvalidTokenError):
        world.authenticate(world.token(role="admin"))


@pytest.mark.parametrize("state", ["deleted", "missing"])
def test_deleted_or_unknown_account_is_an_invalid_token(state: str) -> None:
    world = World(status="deleted")
    if state == "missing":
        world.accounts.accounts.clear()

    with pytest.raises(InvalidTokenError):
        world.authenticate(world.token())


def test_deletion_pending_account_is_refused_with_its_due_date() -> None:
    due_on = date(2026, 12, 10)
    world = World(status="deletion_requested", deletion_due_on=due_on)

    with pytest.raises(AccountDeletionPendingError) as raised:
        world.authenticate(world.token())

    assert raised.value.code == "ACCOUNT_DELETION_PENDING"
    assert raised.value.details == {"deletion_due_on": due_on}


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_contract_staff_role_is_a_principal_role(role: str) -> None:
    world = World(role=role)

    assert world.authenticate(world.token()).role == UserRole(role)
    assert world.validate(world.token()).role == role


# --- signature, expiry and claims -----------------------------------------------------------


def test_expired_access_token_is_token_expired() -> None:
    world = World()
    now = int(datetime.now(UTC).timestamp())
    token = _forged(
        sub=str(world.user_id),
        sid=str(world.session.id),
        kind="app",
        role="user",
        scope="full",
        ver=1,
        iat=now - 1000,
        exp=now - 100,
    )

    with pytest.raises(TokenExpiredError):
        world.authenticate(token)
    assert world.access_state.reads == 0


def test_bad_signature_is_an_invalid_token() -> None:
    world = World()
    token = jwt.encode(
        jwt.decode(world.token(), JWT_SECRET, algorithms=[JWT_ALGORITHM]),
        "another-synthetic-secret-key-of-32-bytes",
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(InvalidTokenError):
        world.authenticate(token)


def test_old_token_with_a_restriction_claim_is_invalid_before_any_state_read(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    world = World(status="banned", scope="account_restricted")
    claims = jwt.decode(world.token(), JWT_SECRET, algorithms=[JWT_ALGORITHM])
    token = _forged(**{**claims, "scope": "account_restricted", "restriction": "banned"})

    with pytest.raises(InvalidTokenError):
        world.authenticate(token)
    assert world.access_state.reads == 0
    assert token not in caplog.text


# --- token kinds and the staff session (epic-2 X9, DEC-C10, CAP-4) -----------------------------


def staff_world(*, idle_for: timedelta | None = timedelta(minutes=5), **fields: object) -> World:
    world = World(role="moderator", kind="staff", **fields)  # type: ignore[arg-type]
    if idle_for is not None:
        world.activity.recorded[world.session.id] = datetime.now(UTC) - idle_for
    return world


def test_a_valid_staff_token_is_forbidden_on_an_app_route() -> None:
    world = staff_world()

    with pytest.raises(ForbiddenError):
        world.authenticate(world.token())


def test_a_valid_app_token_is_forbidden_on_a_staff_route() -> None:
    world = World()

    with pytest.raises(ForbiddenError):
        world.authenticate_staff(world.token())

    assert world.activity.recorded == {}


def test_a_staff_token_of_an_account_without_a_staff_role_is_forbidden() -> None:
    world = World(role="user", kind="staff")
    world.activity.recorded[world.session.id] = datetime.now(UTC)

    with pytest.raises(ForbiddenError):
        world.authenticate_staff(world.token())


def test_a_staff_principal_carries_the_role_and_records_activity() -> None:
    world = staff_world(idle_for=timedelta(minutes=20))
    before = datetime.now(UTC)

    principal = world.authenticate_staff(world.token())

    assert principal == StaffPrincipal(world.user_id, world.session.id, StaffRole.MODERATOR, 1)
    assert world.activity.recorded[world.session.id] >= before


def test_a_background_request_is_authorized_and_is_not_activity() -> None:
    world = staff_world(idle_for=timedelta(minutes=20))
    before = dict(world.activity.recorded)

    principal = world.authenticate_staff(world.token(), record_activity=False)

    assert principal.role is StaffRole.MODERATOR
    assert world.activity.recorded == before


@pytest.mark.parametrize("idle_for", [timedelta(minutes=30), None])
def test_a_background_request_of_an_idle_session_is_refused(idle_for: timedelta | None) -> None:
    world = staff_world(idle_for=idle_for)

    with pytest.raises(SessionIdleExpiredError):
        world.authenticate_staff(world.token(), record_activity=False)


def test_the_row_expiry_does_not_end_a_staff_session_the_activity_key_does() -> None:
    world = staff_world()
    world.access_state.sessions[world.session.id] = CachedSessionState(
        world.user_id, "staff", datetime.now(UTC) - timedelta(hours=1), False
    )

    assert world.authenticate_staff(world.token()).role is StaffRole.MODERATOR


@pytest.mark.parametrize("idle_for", [timedelta(minutes=30), timedelta(hours=2), None])
def test_an_idle_staff_session_is_refused_and_not_revived(idle_for: timedelta | None) -> None:
    world = staff_world(idle_for=idle_for)
    before = dict(world.activity.recorded)

    with pytest.raises(SessionIdleExpiredError):
        world.authenticate_staff(world.token())
    with pytest.raises(SessionIdleExpiredError):
        world.validate(world.token())

    assert world.activity.recorded == before


def test_a_key_that_expires_between_the_check_and_the_touch_is_idle() -> None:
    world = staff_world()

    async def expired(session_id, *, at):  # type: ignore[no-untyped-def]
        return False

    world.activity.touch = expired  # type: ignore[method-assign]

    with pytest.raises(SessionIdleExpiredError):
        world.authenticate_staff(world.token())


@pytest.mark.parametrize("failing", ["get", "touch"])
def test_a_redis_error_on_the_activity_key_is_a_failure_not_a_miss(failing: str) -> None:
    world = staff_world()

    async def broken(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise DependencyUnavailableError("redis")

    setattr(world.activity, failing, broken)

    with pytest.raises(DependencyUnavailableError):
        world.authenticate_staff(world.token())


def test_a_revoked_staff_session_is_revoked_before_it_is_idle() -> None:
    world = staff_world(idle_for=None)
    world.access_state.revoked_sessions.add(world.session.id)

    with pytest.raises(SessionRevokedError):
        world.authenticate_staff(world.token())


@pytest.mark.parametrize(
    ("status", "error"), [("suspended", AccountSuspendedError), ("banned", AccountBannedError)]
)
def test_a_restricted_staff_account_is_refused_and_records_nothing(
    status: str, error: type
) -> None:
    world = staff_world(status=status)
    before = dict(world.activity.recorded)

    with pytest.raises(error):
        world.authenticate_staff(world.token())

    assert world.activity.recorded == before


def test_the_port_validates_a_live_staff_token() -> None:
    world = staff_world()

    claims = world.validate(world.token())

    assert (claims.kind, claims.role) == ("staff", "moderator")
