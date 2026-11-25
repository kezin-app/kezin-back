import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest

from app.modules.auth.application.use_cases.refresh_token import RefreshTokenUseCase
from app.modules.auth.domain.exceptions import (
    AccountDeletionPendingError,
    InvalidRefreshTokenError,
    SessionExpiredError,
    SessionRevokedError,
)
from app.modules.auth.infrastructure.refresh_token_service import OpaqueRefreshTokenService
from tests.access_state import AccessStateStoreSpy
from tests.auth.fakes import (
    JWT_ALGORITHM,
    JWT_SECRET,
    AccountReaderStub,
    InMemoryAuthRepository,
    OutboxSpy,
    UnitOfWorkSpy,
    account,
    auth_session,
    token_service,
)

NOW = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)
REFRESH_TOKENS = OpaqueRefreshTokenService()


class World:
    def __init__(self, *, status: str = "active", scope: str = "full") -> None:
        self.account = account(status=status, version=2)
        self.refresh_token = REFRESH_TOKENS.generate()
        self.session = auth_session(
            self.account.user_id,
            scope=scope,
            refresh_token_hash=REFRESH_TOKENS.hash(self.refresh_token),
            expires_at=NOW + timedelta(days=3),
        )
        self.repository = InMemoryAuthRepository(self.session)
        self.accounts = AccountReaderStub(self.account)
        self.outbox = OutboxSpy()
        self.access_state = AccessStateStoreSpy()
        self.unit_of_work = UnitOfWorkSpy()
        self.use_case = RefreshTokenUseCase(
            self.repository,
            self.accounts,
            self.outbox,
            token_service(),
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

    pair = world.refresh(world.refresh_token)

    assert pair.refresh_token != world.refresh_token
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

    pair = world.refresh(world.refresh_token)

    assert _claims(pair.access_token)["scope"] == expected
    assert world.row.scope == expected


def test_reuse_of_the_previous_token_revokes_the_session() -> None:
    world = World()
    world.refresh(world.refresh_token)

    with pytest.raises(InvalidRefreshTokenError):
        world.refresh(world.refresh_token)

    assert world.row.revoked_at == NOW
    assert world.row.revoke_reason == "token_reuse"
    (event,) = world.outbox.events
    assert event.name == "auth.session.revoked"
    assert event.payload["reason"] == "token_reuse"
    assert world.unit_of_work.commits == 2
    assert world.access_state.marked_revoked == [world.session.id]


def test_unknown_refresh_token_is_invalid_and_revokes_nothing() -> None:
    world = World()

    with pytest.raises(InvalidRefreshTokenError):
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

    with pytest.raises(InvalidRefreshTokenError):
        world.refresh(world.refresh_token)
