import asyncio
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.auth.application.use_cases.refresh_token import RefreshTokenUseCase
from app.modules.auth.domain.exceptions import (
    AccountDeletionPendingError,
    RefreshTokenInvalidError,
    SessionExpiredError,
    SessionRevokedError,
)
from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)
from tests.access_state import AccessStateStoreSpy
from tests.auth.fakes import (
    JWT_ALGORITHM,
    JWT_SECRET,
    AccountReaderStub,
    ConsentReaderStub,
    InMemoryAuthRepository,
    OutboxSpy,
    UnitOfWorkSpy,
    access_token_signer,
    account,
    auth_session,
)

NOW = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)
REFRESH_TOKENS = OpaqueRefreshTokenGenerator()
REFRESH_LOGGER = "app.modules.auth.application.use_cases.refresh_token"
REUSE_LOGGER = "app.modules.auth.application.operations.revoke_reused_refresh_token_operation"
CASE_ID = UUID("8f0b8a51-3c1e-4a53-9a8e-0d6a8f8b3c21")


class World:
    def __init__(
        self,
        *,
        status: str = "active",
        scope: str = "full",
        pending_consents: bool = False,
        access_state: AccessStateStoreSpy | None = None,
        **account_fields: object,
    ) -> None:
        self.account = account(status=status, version=2, **account_fields)  # type: ignore[arg-type]
        self.refresh_token = REFRESH_TOKENS.generate()
        self.session = auth_session(
            self.account.user_id,
            scope=scope,
            refresh_token_hash=REFRESH_TOKENS.hash(self.refresh_token),
            expires_at=NOW + timedelta(days=3),
        )
        self.repository = InMemoryAuthRepository(self.session)
        self.accounts = AccountReaderStub(self.account)
        self.consents = ConsentReaderStub(pending=pending_consents)
        self.outbox = OutboxSpy()
        self.access_state = access_state or AccessStateStoreSpy()
        self.unit_of_work = UnitOfWorkSpy()
        self.use_case = RefreshTokenUseCase(
            self.repository,
            self.accounts,
            self.consents,
            self.outbox,
            access_token_signer(),
            REFRESH_TOKENS,
            self.access_state,
            self.unit_of_work,
            refresh_expire_days=30,
            clock=lambda: NOW,
        )

    def refresh(self, token: str):
        return asyncio.run(self.use_case.execute(token))

    @property
    def row(self):
        return self.repository.sessions[self.session.id]


def _claims(token: str) -> dict[str, object]:
    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM], options={"verify_exp": False})


def test_refresh_rotates_the_token_in_place_and_moves_the_expiry() -> None:
    world = World()

    result = world.refresh(world.refresh_token)
    pair = result.tokens

    assert pair.refresh_token != world.refresh_token
    assert pair.refresh_expires_at == NOW + timedelta(days=30)
    assert pair.access_expires_at == datetime.fromtimestamp(
        int(_claims(pair.access_token)["exp"]),
        tz=UTC,  # type: ignore[call-overload]
    )
    assert result.session_scope == "full"
    assert result.account_restriction is None
    assert result.consent_required is False
    assert world.row.refresh_token_hash == REFRESH_TOKENS.hash(pair.refresh_token)
    assert world.row.previous_refresh_token_hash == REFRESH_TOKENS.hash(world.refresh_token)
    assert world.row.expires_at == NOW + timedelta(days=30)
    assert world.row.last_active_at == NOW
    claims = _claims(pair.access_token)
    assert claims["sid"] == str(world.session.id)
    assert claims["ver"] == 2
    assert claims["scope"] == "full"
    assert world.unit_of_work.commits == 1
    assert world.access_state.forgotten_sessions == [world.session.id]
    assert world.outbox.events == []


@pytest.mark.parametrize(
    ("status", "scope", "expected"),
    [
        ("banned", "full", "account_restricted"),
        ("suspended", "full", "account_restricted"),
        ("active", "account_restricted", "full"),
    ],
)
def test_refresh_re_derives_the_scope_from_the_current_status(
    status: str, scope: str, expected: str
) -> None:
    world = World(status=status, scope=scope)

    result = world.refresh(world.refresh_token)

    assert _claims(result.tokens.access_token)["scope"] == expected
    assert result.session_scope == expected
    assert world.row.scope == expected
    if expected == "full":
        assert result.account_restriction is None
    else:
        assert result.account_restriction is not None
        assert result.account_restriction.status == status


def test_reuse_of_the_previous_token_revokes_the_session(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    world.refresh(world.refresh_token)

    with (
        caplog.at_level(logging.WARNING, logger=REUSE_LOGGER),
        pytest.raises(RefreshTokenInvalidError),
    ):
        world.refresh(world.refresh_token)

    (record,) = [r for r in caplog.records if r.name == REUSE_LOGGER]
    assert record.levelno == logging.WARNING
    assert str(world.session.id) in record.getMessage()
    assert world.refresh_token not in caplog.text
    assert world.row.revoked_by_session_id is None

    assert world.row.revoked_at == NOW
    assert world.row.revoke_reason == "token_reuse"
    (event,) = world.outbox.events
    assert event.name == "auth.session.revoked"
    assert event.payload["reason"] == "token_reuse"
    assert world.unit_of_work.commits == 2
    assert world.access_state.marked_revoked == [world.session.id]


def test_unknown_refresh_token_is_invalid_and_revokes_nothing() -> None:
    world = World()

    with pytest.raises(RefreshTokenInvalidError):
        world.refresh("not-a-token")

    assert world.row.revoked_at is None
    assert world.unit_of_work.commits == 0
    assert world.unit_of_work.rollbacks == 1


def test_revoked_session_is_session_revoked() -> None:
    world = World()
    world.repository.sessions[world.session.id] = replace(world.session, revoked_at=NOW)

    with pytest.raises(SessionRevokedError):
        world.refresh(world.refresh_token)


def test_expired_session_is_session_expired() -> None:
    world = World()
    world.repository.sessions[world.session.id] = replace(world.session, expires_at=NOW)

    with pytest.raises(SessionExpiredError):
        world.refresh(world.refresh_token)
    assert world.unit_of_work.commits == 0


def test_deletion_pending_account_cannot_refresh() -> None:
    world = World(status="deletion_requested")

    with pytest.raises(AccountDeletionPendingError):
        world.refresh(world.refresh_token)
    assert world.row.refresh_token_hash == REFRESH_TOKENS.hash(world.refresh_token)


@pytest.mark.parametrize("state", ["deleted", "unknown"])
def test_deleted_or_unknown_account_cannot_refresh(state: str) -> None:
    world = World(status="deleted")
    if state == "unknown":
        world.accounts.accounts = {uuid4(): world.account}

    with pytest.raises(RefreshTokenInvalidError):
        world.refresh(world.refresh_token)


def test_reuse_of_a_token_rotated_twice_ago_is_invalid_and_revokes_nothing() -> None:
    world = World()
    second = world.refresh(world.refresh_token).tokens.refresh_token
    world.refresh(second)

    with pytest.raises(RefreshTokenInvalidError):
        world.refresh(world.refresh_token)

    assert world.row.revoked_at is None
    assert world.outbox.events == []


def test_suspended_account_gets_the_restriction_of_its_summary() -> None:
    until = NOW + timedelta(days=7)
    world = World(status="suspended", status_until=until, reason="spam", case_id=CASE_ID)

    result = world.refresh(world.refresh_token)

    assert result.session_scope == "account_restricted"
    restriction = result.account_restriction
    assert restriction is not None
    assert restriction.status == "suspended"
    assert restriction.blocked_until == until
    assert restriction.status_reason_code == "spam"
    assert restriction.appeal_case_id == CASE_ID


@pytest.mark.parametrize("pending", [True, False])
def test_consent_required_comes_from_the_consent_reader(pending: bool) -> None:
    world = World(pending_consents=pending)

    result = world.refresh(world.refresh_token)

    assert result.consent_required is pending
    assert world.consents.reads == [world.account.user_id]


class FailingAccessState(AccessStateStoreSpy):
    def __init__(self, *, fail: str) -> None:
        super().__init__()
        self.fail = fail

    async def mark_sessions_revoked(self, session_ids) -> None:  # type: ignore[no-untyped-def]
        if self.fail == "mark":
            raise DependencyUnavailableError("redis")
        await super().mark_sessions_revoked(session_ids)

    async def forget_sessions(self, session_ids) -> None:  # type: ignore[no-untyped-def]
        if self.fail == "forget":
            raise DependencyUnavailableError("redis")
        await super().forget_sessions(session_ids)


def test_reuse_revocation_fails_closed_when_the_tombstone_cannot_be_written(
    caplog: pytest.LogCaptureFixture,
) -> None:
    access_state = FailingAccessState(fail="none")
    world = World(access_state=access_state)
    world.refresh(world.refresh_token)
    access_state.fail = "mark"

    with (
        caplog.at_level(logging.WARNING, logger=REFRESH_LOGGER),
        pytest.raises(DependencyUnavailableError),
    ):
        world.refresh(world.refresh_token)

    assert any(
        r.levelno == logging.ERROR and "refresh_reuse_revocation_rolled_back" in r.getMessage()
        for r in caplog.records
    )

    # The revocation is rolled back with the request; only the first refresh committed.
    assert world.unit_of_work.commits == 1
    assert world.unit_of_work.rollbacks == 1
    assert access_state.revoked_sessions == set()


def test_a_reuse_after_a_failed_tombstone_is_detected_and_revoked_again() -> None:
    access_state = FailingAccessState(fail="none")
    world = World(access_state=access_state)
    world.refresh(world.refresh_token)
    access_state.fail = "mark"
    with pytest.raises(DependencyUnavailableError):
        world.refresh(world.refresh_token)
    access_state.fail = "none"
    world.row.revoked_at = None
    world.row.revoke_reason = None

    with pytest.raises(RefreshTokenInvalidError):
        world.refresh(world.refresh_token)

    assert world.row.revoke_reason == "token_reuse"
    assert access_state.revoked_sessions == {world.row.id}
    assert world.unit_of_work.commits == 2


def test_refresh_returns_the_new_pair_when_the_cache_cannot_be_cleared(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World(access_state=FailingAccessState(fail="forget"))

    with caplog.at_level(logging.WARNING, logger=REFRESH_LOGGER):
        result = world.refresh(world.refresh_token)

    assert world.row.refresh_token_hash == REFRESH_TOKENS.hash(result.tokens.refresh_token)
    assert world.unit_of_work.commits == 1
    (record,) = [r for r in caplog.records if r.name == REFRESH_LOGGER]
    assert record.levelno == logging.WARNING


def test_previous_token_of_a_revoked_session_is_session_revoked_without_a_reuse(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    world.refresh(world.refresh_token)
    world.repository.sessions[world.session.id] = replace(world.row, revoked_at=NOW)

    with (
        caplog.at_level(logging.WARNING, logger=REUSE_LOGGER),
        pytest.raises(SessionRevokedError),
    ):
        world.refresh(world.refresh_token)

    assert world.outbox.events == []
    assert [r for r in caplog.records if r.name == REUSE_LOGGER] == []
