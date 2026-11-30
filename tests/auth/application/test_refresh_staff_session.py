import asyncio
import logging
from datetime import timedelta

import jwt
import pytest

from app.common.authorization.exceptions import AccountBannedError, AccountSuspendedError
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.auth.application.use_cases.refresh_staff_session import RefreshStaffSessionUseCase
from app.modules.auth.domain.exceptions import (
    RefreshTokenInvalidError,
    SessionIdleExpiredError,
    SessionRevokedError,
)
from tests.auth.fakes import JWT_ALGORITHM, JWT_SECRET, auth_session
from tests.auth.staff_session_world import (
    REFRESH_TOKENS,
    STAFF_NOW,
    StaffSessionWorld,
    staff_token_signer,
)


def refresh(world: StaffSessionWorld, token: str | None):  # type: ignore[no-untyped-def]
    use_case = RefreshStaffSessionUseCase(
        world.repository,
        world.accounts,
        world.people,
        world.outbox,
        staff_token_signer(),
        REFRESH_TOKENS,
        world.activity,
        world.access_state,
        world.unit_of_work,
        clock=lambda: STAFF_NOW,
    )
    return asyncio.run(use_case.execute(token))


def test_refresh_rotates_the_token_and_flushes_the_activity_into_the_row() -> None:
    world = StaffSessionWorld(idle_for=timedelta(minutes=10), is_emergency=True)
    last_activity = STAFF_NOW - timedelta(minutes=10)

    result = refresh(world, world.refresh_token)

    assert result.refresh_token != world.refresh_token
    assert world.row.refresh_token_hash == REFRESH_TOKENS.hash(result.refresh_token)
    assert world.row.previous_refresh_token_hash == REFRESH_TOKENS.hash(world.refresh_token)
    assert world.row.last_active_at == last_activity
    assert world.row.expires_at == last_activity + timedelta(minutes=30) == result.idle_expires_at
    assert world.row.scope == "full" and world.row.kind == "staff"
    claims = jwt.decode(result.access_token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    assert (claims["kind"], claims["role"], claims["scope"], claims["sid"]) == (
        "staff",
        "admin",
        "full",
        str(world.session.id),
    )
    assert claims["exp"] - claims["iat"] == 300
    assert (result.staff.email, result.staff.display_name, result.staff.role) == (
        "anna@example.com",
        "Anna Admin",
        "admin",
    )
    assert result.staff.is_emergency is True
    assert world.unit_of_work.commits == 1 and world.unit_of_work.rollbacks == 0
    assert world.access_state.forgotten_sessions == [world.session.id]
    assert world.outbox.events == []


def test_a_refresh_is_not_activity() -> None:
    world = StaffSessionWorld(idle_for=timedelta(minutes=29))

    refresh(world, world.refresh_token)

    assert world.activity.recorded == {world.session.id: STAFF_NOW - timedelta(minutes=29)}


@pytest.mark.parametrize("idle_for", [timedelta(minutes=30), timedelta(hours=3), None])
def test_an_idle_session_is_revoked_and_the_revocation_is_committed(
    idle_for: timedelta | None,
) -> None:
    world = StaffSessionWorld(idle_for=idle_for)

    with pytest.raises(SessionIdleExpiredError):
        refresh(world, world.refresh_token)

    assert world.row.revoked_at == STAFF_NOW
    assert world.row.revoke_reason == "idle_timeout"
    assert world.row.refresh_token_hash == REFRESH_TOKENS.hash(world.refresh_token)
    assert world.event_names() == ["auth.session.revoked"]
    assert world.outbox.events[0].payload["reason"] == "idle_timeout"
    assert world.access_state.marked_revoked == [world.session.id]
    assert world.unit_of_work.commits == 1 and world.unit_of_work.rollbacks == 0


def test_the_idle_revocation_fails_closed_when_the_tombstone_cannot_be_written() -> None:
    world = StaffSessionWorld(idle_for=None)

    async def failing(session_ids):  # type: ignore[no-untyped-def]
        raise DependencyUnavailableError("redis")

    world.access_state.mark_sessions_revoked = failing  # type: ignore[method-assign]

    with pytest.raises(DependencyUnavailableError):
        refresh(world, world.refresh_token)

    assert world.unit_of_work.commits == 0 and world.unit_of_work.rollbacks == 1


def test_a_redis_error_on_the_activity_key_fails_the_refresh() -> None:
    world = StaffSessionWorld()
    world.activity.fail = True

    with pytest.raises(DependencyUnavailableError):
        refresh(world, world.refresh_token)

    assert world.row.revoked_at is None
    assert world.row.refresh_token_hash == REFRESH_TOKENS.hash(world.refresh_token)
    assert world.unit_of_work.commits == 0 and world.unit_of_work.rollbacks == 1


@pytest.mark.parametrize("token", [None, "", "not-a-token"])
def test_a_missing_or_unknown_token_is_invalid(token: str | None) -> None:
    world = StaffSessionWorld()

    with pytest.raises(RefreshTokenInvalidError):
        refresh(world, token)

    assert world.row.revoked_at is None


def test_the_token_of_an_app_session_is_invalid_here() -> None:
    world = StaffSessionWorld()
    app_token = REFRESH_TOKENS.generate()
    world.repository.sessions[world.session.id] = auth_session(
        world.user_id,
        session_id=world.session.id,
        kind="app",
        refresh_token_hash=REFRESH_TOKENS.hash(app_token),
    )

    with pytest.raises(RefreshTokenInvalidError):
        refresh(world, app_token)

    assert world.row.revoked_at is None
    assert world.row.previous_refresh_token_hash is None


def test_a_rotated_token_presented_again_revokes_the_session(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = StaffSessionWorld()
    first = refresh(world, world.refresh_token)

    with caplog.at_level(logging.WARNING), pytest.raises(RefreshTokenInvalidError):
        refresh(world, world.refresh_token)

    assert world.row.revoke_reason == "token_reuse"
    assert world.event_names() == ["auth.session.revoked"]
    assert world.access_state.marked_revoked == [world.session.id]
    assert world.unit_of_work.commits == 2
    assert world.refresh_token not in caplog.text and first.refresh_token not in caplog.text


def test_the_previous_token_of_an_app_session_is_not_a_reuse_here() -> None:
    world = StaffSessionWorld()
    old_app_token = REFRESH_TOKENS.generate()
    world.repository.sessions[world.session.id] = auth_session(
        world.user_id,
        session_id=world.session.id,
        kind="app",
        refresh_token_hash=REFRESH_TOKENS.hash(REFRESH_TOKENS.generate()),
        previous_refresh_token_hash=REFRESH_TOKENS.hash(old_app_token),
    )

    with pytest.raises(RefreshTokenInvalidError):
        refresh(world, old_app_token)

    assert world.row.revoked_at is None
    assert world.outbox.events == []


def test_a_revoked_session_is_session_revoked() -> None:
    world = StaffSessionWorld()
    world.repository.sessions[world.session.id] = auth_session(
        world.user_id,
        session_id=world.session.id,
        kind="staff",
        refresh_token_hash=world.session.refresh_token_hash,
        revoked_at=STAFF_NOW - timedelta(minutes=1),
    )

    with pytest.raises(SessionRevokedError):
        refresh(world, world.refresh_token)

    assert world.unit_of_work.rollbacks == 1


@pytest.mark.parametrize(
    ("status", "error"), [("suspended", AccountSuspendedError), ("banned", AccountBannedError)]
)
def test_a_restricted_account_is_refused_without_rotation(status: str, error: type) -> None:
    world = StaffSessionWorld(status=status)

    with pytest.raises(error):
        refresh(world, world.refresh_token)

    assert world.row.refresh_token_hash == REFRESH_TOKENS.hash(world.refresh_token)


@pytest.mark.parametrize(
    ("role", "status"),
    [("user", "active"), ("admin", "deleted"), ("admin", "deletion_requested")],
)
def test_an_account_that_is_not_staff_or_is_gone_is_invalid(role: str, status: str) -> None:
    world = StaffSessionWorld(role=role, status=status)

    with pytest.raises(RefreshTokenInvalidError):
        refresh(world, world.refresh_token)


def test_disabled_or_missing_credentials_are_invalid() -> None:
    disabled = StaffSessionWorld(disabled_at=STAFF_NOW)
    with pytest.raises(RefreshTokenInvalidError):
        refresh(disabled, disabled.refresh_token)

    missing = StaffSessionWorld()
    missing.repository.staff_credentials.clear()
    with pytest.raises(RefreshTokenInvalidError):
        refresh(missing, missing.refresh_token)


def test_refresh_returns_the_new_pair_when_the_cache_cannot_be_cleared(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = StaffSessionWorld()

    async def failing(session_ids):  # type: ignore[no-untyped-def]
        raise DependencyUnavailableError("redis")

    world.access_state.forget_sessions = failing  # type: ignore[method-assign]

    with caplog.at_level(logging.WARNING):
        result = refresh(world, world.refresh_token)

    assert world.row.refresh_token_hash == REFRESH_TOKENS.hash(result.refresh_token)
    assert "refresh_cache_forget_failed" in caplog.text
