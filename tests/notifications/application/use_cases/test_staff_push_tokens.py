"""Register, delete, session-revoked, user-deleted and purge use cases of the staff web-push
tokens (story 20-14)."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.common.authorization.enums import StaffRole
from app.modules.notifications.application.use_cases.delete_staff_push_token import (
    DeleteStaffPushTokenUseCase,
)
from app.modules.notifications.application.use_cases.purge_stale_staff_push_tokens import (
    PurgeStaleStaffPushTokensUseCase,
)
from app.modules.notifications.application.use_cases.register_staff_push_token import (
    RegisterStaffPushTokenUseCase,
)
from app.modules.notifications.application.use_cases.remove_deleted_user_staff_push_tokens import (
    RemoveDeletedUserStaffPushTokensUseCase,
)
from app.modules.notifications.application.use_cases.remove_revoked_session_staff_push_token import (
    RemoveRevokedSessionStaffPushTokenUseCase,
)
from app.modules.notifications.domain.exceptions import PushTokenInvalidError
from tests.notifications.application.use_cases._staff_inbox_doubles import (
    DB_SESSION,
    NOW,
    AuditSpy,
    UnitOfWork,
    audit_context,
    staff,
)
from tests.notifications.application.use_cases._staff_push_doubles import (
    StaffCipher,
    StaffHasher,
    StaffTokens,
)

TOKEN = "fcm-web-token-0123456789"
OTHER_TOKEN = "fcm-web-token-abcdefghij"


def _register(tokens: StaffTokens, spy: AuditSpy, uow: UnitOfWork) -> RegisterStaffPushTokenUseCase:
    return RegisterStaffPushTokenUseCase(
        tokens,  # type: ignore[arg-type]
        StaffCipher(),
        StaffHasher(),
        audit_context(spy),
        DB_SESSION,
        uow,
        clock=lambda: NOW,
    )


def test_registration_stores_the_token_audits_without_it_and_commits() -> None:
    tokens, spy, uow = StaffTokens(), AuditSpy(), UnitOfWork()
    principal = staff(StaffRole.MODERATOR)

    stored = asyncio.run(_register(tokens, spy, uow).execute(principal, TOKEN, "kk"))

    assert (stored.user_id, stored.session_id, stored.language) == (
        principal.user_id,
        principal.session_id,
        "kk",
    )
    assert uow.commits == 1
    [entry] = spy.actions
    assert entry.action == "notifications.staff_push_token.register"
    assert (entry.object_type, entry.object_id) == ("staff_push_token", stored.id)
    assert entry.details == {"language": "kk"}
    assert TOKEN not in repr(entry)
    assert entry.actor.actor_id == principal.user_id


def test_registering_again_keeps_one_row_for_the_session() -> None:
    tokens, spy, uow = StaffTokens(), AuditSpy(), UnitOfWork()
    principal = staff()
    use_case = _register(tokens, spy, uow)

    first = asyncio.run(use_case.execute(principal, TOKEN, "ru"))
    second = asyncio.run(use_case.execute(principal, OTHER_TOKEN, "en"))

    assert first.id == second.id and len(tokens.rows) == 1
    assert tokens.rows[second.id]["language"] == "en"


def test_a_token_moves_to_the_staff_member_who_registers_it_last() -> None:
    tokens, spy, uow = StaffTokens(), AuditSpy(), UnitOfWork()
    first, second = staff(), staff()
    use_case = _register(tokens, spy, uow)

    asyncio.run(use_case.execute(first, TOKEN, "ru"))
    moved = asyncio.run(use_case.execute(second, TOKEN, "ru"))

    assert [row["user_id"] for row in tokens.rows.values()] == [second.user_id]
    assert moved.session_id == second.session_id


@pytest.mark.parametrize("token", ["short", "has space in the token", "tokén-with-accents-0123"])
def test_a_malformed_token_is_push_token_invalid_and_writes_nothing(token: str) -> None:
    tokens, spy, uow = StaffTokens(), AuditSpy(), UnitOfWork()

    with pytest.raises(PushTokenInvalidError):
        asyncio.run(_register(tokens, spy, uow).execute(staff(), token, "ru"))

    assert not tokens.rows and not spy.actions and uow.commits == 0


def test_a_failed_audit_rolls_the_registration_back() -> None:
    tokens, uow = StaffTokens(), UnitOfWork()

    class FailingSpy(AuditSpy):
        async def record_action(self, session, entry):  # type: ignore[no-untyped-def]
            raise RuntimeError("audit down")

    with pytest.raises(RuntimeError):
        asyncio.run(_register(tokens, FailingSpy(), uow).execute(staff(), TOKEN, "ru"))

    assert uow.commits == 0 and uow.rollbacks == 1


def test_delete_removes_the_session_token_and_audits_it() -> None:
    tokens, spy, uow = StaffTokens(), AuditSpy(), UnitOfWork()
    principal = staff()
    stored = asyncio.run(_register(tokens, spy, uow).execute(principal, TOKEN, "ru"))
    spy.actions.clear()
    uow.commits = 0

    asyncio.run(
        DeleteStaffPushTokenUseCase(tokens, audit_context(spy), DB_SESSION, uow).execute(  # type: ignore[arg-type]
            principal
        )
    )

    assert not tokens.rows and uow.commits == 1
    [entry] = spy.actions
    assert entry.action == "notifications.staff_push_token.delete"
    assert entry.object_id == stored.id and TOKEN not in repr(entry)


def test_delete_without_a_token_writes_nothing() -> None:
    tokens, spy, uow = StaffTokens(), AuditSpy(), UnitOfWork()

    asyncio.run(
        DeleteStaffPushTokenUseCase(tokens, audit_context(spy), DB_SESSION, uow).execute(  # type: ignore[arg-type]
            staff()
        )
    )

    assert not spy.actions and uow.commits == 0


@pytest.mark.parametrize(
    ("reason", "removed"),
    [
        ("sign_out", True),
        ("revoked_by_user", True),
        ("expired", True),
        ("account_status", True),
        ("account_linked", True),
        ("token_reuse", True),
        ("idle_timeout", False),
    ],
)
def test_a_revoked_session_loses_its_token_except_for_idle_timeout(
    reason: str, removed: bool
) -> None:
    tokens = StaffTokens()
    principal = staff()
    asyncio.run(_register(tokens, AuditSpy(), UnitOfWork()).execute(principal, TOKEN, "ru"))
    other = staff()
    asyncio.run(_register(tokens, AuditSpy(), UnitOfWork()).execute(other, OTHER_TOKEN, "ru"))

    result = asyncio.run(
        RemoveRevokedSessionStaffPushTokenUseCase(tokens).execute(  # type: ignore[arg-type]
            principal.session_id, reason
        )
    )

    assert result is removed
    assert len(tokens.rows) == (1 if removed else 2)
    assert any(row["session_id"] == other.session_id for row in tokens.rows.values())


def test_the_revocation_of_an_unknown_session_does_nothing() -> None:
    tokens = StaffTokens()

    assert not asyncio.run(
        RemoveRevokedSessionStaffPushTokenUseCase(tokens).execute(uuid4(), "sign_out")  # type: ignore[arg-type]
    )


def test_a_deleted_user_loses_every_staff_token() -> None:
    tokens = StaffTokens()
    gone, kept = uuid4(), uuid4()
    tokens.add(gone, b"first-token-0123456")
    tokens.add(gone, b"second-token-012345")
    tokens.add(kept, b"third-token-0123456")

    removed = asyncio.run(RemoveDeletedUserStaffPushTokensUseCase(tokens).execute(gone))  # type: ignore[arg-type]

    assert removed == 2 and [row["user_id"] for row in tokens.rows.values()] == [kept]


def test_the_purge_deletes_tokens_not_registered_for_thirty_days() -> None:
    tokens = StaffTokens()
    now = datetime(2026, 12, 5, 3, 15, tzinfo=UTC)
    stale = tokens.add(uuid4(), b"stale-token-012345678")
    fresh = tokens.add(uuid4(), b"fresh-token-012345678")
    boundary = tokens.add(uuid4(), b"edge-token-0123456789")
    tokens.rows[stale]["updated_at"] = now - timedelta(days=30, seconds=1)
    tokens.rows[fresh]["updated_at"] = now - timedelta(days=29)
    tokens.rows[boundary]["updated_at"] = now - timedelta(days=30)

    purged = asyncio.run(PurgeStaleStaffPushTokensUseCase(tokens, lambda: now).execute())  # type: ignore[arg-type]

    assert purged == 1 and set(tokens.rows) == {fresh, boundary}
