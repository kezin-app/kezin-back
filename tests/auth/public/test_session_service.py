import asyncio
import hashlib
from datetime import UTC, date, datetime, timedelta
from typing import cast
from uuid import uuid4

import jwt
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.modules.auth.domain.exceptions import AccountDeletionPendingError, AccountNotAvailableError
from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)
from app.modules.auth.public.session_service import AuthSessionService
from tests.access_state import AccessStateStoreSpy
from tests.auth.fakes import (
    JWT_ALGORITHM,
    JWT_SECRET,
    AccountReaderStub,
    InMemoryAuthRepository,
    OutboxSpy,
    access_token_signer,
    account,
    auth_session,
)

NOW = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)
DEVICE = SessionDevice(platform="android", device_label="Pixel 9", app_version="1.2.0")
DB_SESSION = cast(AsyncSession, object())


class World:
    def __init__(self, *accounts: object) -> None:
        self.repository = InMemoryAuthRepository()
        self.accounts = AccountReaderStub(*accounts)  # type: ignore[arg-type]
        self.outbox = OutboxSpy()
        self.access_state = AccessStateStoreSpy()
        self.sessions_used: list[object] = []

        def repository_for(session: AsyncSession) -> InMemoryAuthRepository:
            self.sessions_used.append(session)
            return self.repository

        self.service = AuthSessionService(
            repository_for=repository_for,
            account_reader_for=lambda session: self.accounts,
            outbox_for=lambda session: self.outbox,
            tokens=access_token_signer(),
            refresh_tokens=OpaqueRefreshTokenGenerator(),
            access_state=self.access_state,
            refresh_expire_days=30,
            clock=lambda: NOW,
        )

    def issue(self, user_id: object) -> IssuedTokens:
        return asyncio.run(self.service.issue_session(DB_SESSION, user_id, DEVICE))  # type: ignore[arg-type]

    def revoke_all(self, user_id: object, reason: str = "account_status") -> int:
        return asyncio.run(
            self.service.revoke_all_sessions(DB_SESSION, user_id, reason)  # type: ignore[arg-type]
        )


def _claims(token: str) -> dict[str, object]:
    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM], options={"verify_exp": False})


# --- issue_session --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "scope"),
    [("active", "full"), ("suspended", "account_restricted"), ("banned", "account_restricted")],
)
def test_issue_session_derives_the_scope_from_the_account_status(status: str, scope: str) -> None:
    summary = account(status=status, version=5)
    world = World(summary)

    issued = world.issue(summary.user_id)

    assert issued.session_scope == scope
    claims = _claims(issued.access_token)
    assert claims["scope"] == scope
    (row,) = world.repository.sessions.values()
    assert row.scope == scope


def test_access_token_carries_exactly_the_contract_claims() -> None:
    summary = account(role="admin", version=7)
    world = World(summary)

    issued = world.issue(summary.user_id)

    claims = _claims(issued.access_token)
    (row,) = world.repository.sessions.values()
    assert set(claims) == {"sub", "sid", "kind", "role", "scope", "ver", "iat", "exp"}
    assert claims["sub"] == str(summary.user_id)
    assert claims["sid"] == str(row.id)
    assert claims["kind"] == "app"
    assert claims["role"] == "admin"
    assert claims["ver"] == 7
    assert claims["exp"] - claims["iat"] == 15 * 60  # type: ignore[operator]
    assert issued.access_expires_at == datetime.fromtimestamp(claims["exp"], UTC)  # type: ignore[arg-type]


def test_issue_session_writes_one_row_with_only_the_refresh_token_hash() -> None:
    summary = account()
    world = World(summary)

    issued = world.issue(summary.user_id)

    (row,) = world.repository.sessions.values()
    assert row.user_id == summary.user_id
    assert row.kind == "app"
    assert row.platform == "android"
    assert row.device_label == "Pixel 9"
    assert row.app_version == "1.2.0"
    assert row.refresh_token_hash == hashlib.sha256(issued.refresh_token.encode()).hexdigest()
    assert issued.refresh_token not in row.refresh_token_hash
    assert row.previous_refresh_token_hash is None
    assert row.created_at == row.last_active_at == NOW
    assert row.expires_at == issued.refresh_expires_at == NOW + timedelta(days=30)
    assert row.revoked_at is None
    assert world.sessions_used == [DB_SESSION]


def test_issue_session_emits_session_created_in_the_callers_transaction() -> None:
    summary = account(status="banned")
    world = World(summary)

    world.issue(summary.user_id)

    (row,) = world.repository.sessions.values()
    (event,) = world.outbox.events
    assert event.name == "auth.session.created"
    assert event.version == 1
    assert event.aggregate_id == row.id
    assert event.payload == {
        "user_id": summary.user_id,
        "session_id": row.id,
        "kind": "app",
        "platform": "android",
        "scope": "account_restricted",
        "created_at": NOW,
    }


def test_every_session_gets_its_own_refresh_token() -> None:
    summary = account()
    world = World(summary)

    first = world.issue(summary.user_id)
    second = world.issue(summary.user_id)

    assert first.refresh_token != second.refresh_token
    assert len(world.repository.sessions) == 2


def test_deletion_pending_account_gets_no_session() -> None:
    summary = account(status="deletion_requested", deletion_due_on=date(2026, 12, 10))
    world = World(summary)

    with pytest.raises(AccountDeletionPendingError) as raised:
        world.issue(summary.user_id)

    assert raised.value.details == {"deletion_due_on": date(2026, 12, 10)}
    assert world.repository.sessions == {}
    assert world.outbox.events == []


@pytest.mark.parametrize("state", ["deleted", "unknown"])
def test_deleted_or_unknown_account_gets_no_session(state: str) -> None:
    summary = account(status="deleted")
    world = World(summary)

    with pytest.raises(AccountNotAvailableError):
        world.issue(summary.user_id if state == "deleted" else uuid4())

    assert world.repository.sessions == {}
    assert world.outbox.events == []


# --- revoke_all_sessions --------------------------------------------------------------------


def test_revoke_all_sessions_revokes_every_active_session_in_ascending_order() -> None:
    summary = account()
    world = World(summary)
    sessions = [auth_session(summary.user_id) for _ in range(3)]
    already_revoked = auth_session(summary.user_id, revoked_at=NOW - timedelta(days=1))
    other_user = auth_session(uuid4())
    for session in [*sessions, already_revoked, other_user]:
        world.repository.sessions[session.id] = session

    count = world.revoke_all(summary.user_id, "account_linked")

    expected = sorted(session.id for session in sessions)
    assert count == 3
    assert [event.aggregate_id for event in world.outbox.events] == expected
    for event, session_id in zip(world.outbox.events, expected, strict=True):
        assert event.name == "auth.session.revoked"
        assert event.payload == {
            "user_id": summary.user_id,
            "session_id": session_id,
            "revoked_by_session_id": None,
            "reason": "account_linked",
            "at": NOW,
        }
        row = world.repository.sessions[session_id]
        assert row.revoked_at == NOW
        assert row.revoke_reason == "account_linked"
    assert world.repository.sessions[already_revoked.id].revoke_reason is None
    assert world.repository.sessions[other_user.id].revoked_at is None
    assert world.access_state.marked_revoked == expected
    assert world.access_state.forgotten_sessions == []


def test_revoke_all_sessions_of_an_unknown_user_revokes_nothing() -> None:
    world = World()

    assert world.revoke_all(uuid4()) == 0
    assert world.outbox.events == []
    assert world.access_state.marked_revoked == []
