"""`ConfirmAccountLinkUseCase` with in-memory doubles (story 2-7).

The stack-level matrix is in
`tests/auth/integration/test_phone_verification_api_integration.py`.
"""

import logging
from uuid import uuid4

import pytest

from app.modules.auth.domain.exceptions import (
    AccountDeletionPendingError,
    AccountLinkNotAllowedError,
    LinkTokenInvalidError,
)
from app.modules.auth.domain.rules.account_link import LINK_TOKEN_TTL
from app.modules.auth.domain.rules.otp import OtpPurpose
from tests.auth.fakes import account
from tests.auth.phone_verification_harness import (
    CODE,
    DEVICE,
    NOW,
    PHONE,
    Harness,
    MergeSpy,
    run_async,
)

LINK_LOGGER = "app.modules.auth.application.use_cases.confirm_account_link"


def _link_ready(harness: Harness, *, owner_status: str = "active") -> str:
    harness.accounts.accounts[harness.owner] = account(harness.owner, status=owner_status)
    harness.bind(harness.owner, "phone", PHONE)
    harness.bind(harness.caller, "google", "synthetic-google-sub")
    return harness.issue_link()


@run_async
async def test_confirm_moves_the_identity_closes_the_account_and_signs_in_to_a() -> None:
    harness = Harness()
    token = _link_ready(harness)

    result = await harness.confirm().execute(harness.caller, token, DEVICE)

    assert result.user_id == harness.owner
    assert result.account_restriction is None
    assert harness.repository.identities[("google", "synthetic-google-sub")][0] == harness.owner
    assert harness.merge.closed == [(harness.caller, harness.owner)]
    assert harness.sessions.revoked == [(harness.caller, "account_linked")]
    assert harness.sessions.issued == [(harness.owner, DEVICE)]
    (event,) = harness.outbox.events
    assert event.name == "auth.identity.linked"
    assert event.payload == {
        "user_id": harness.owner,
        "provider": "google",
        "from_user_id": harness.caller,
        "linked_at": NOW,
    }
    assert harness.links.saved == {}
    assert harness.unit_of_work.commits == 1


@run_async
async def test_confirm_into_a_banned_account_gives_a_restricted_session() -> None:
    harness = Harness()
    token = _link_ready(harness, owner_status="banned")

    result = await harness.confirm().execute(harness.caller, token, DEVICE)

    assert result.session_scope.value == "account_restricted"
    assert result.account_restriction is not None
    assert result.account_restriction.status == "banned"


@run_async
async def test_an_unknown_used_or_expired_link_token_is_invalid() -> None:
    harness = Harness()
    token = _link_ready(harness)

    with pytest.raises(LinkTokenInvalidError):
        await harness.confirm().execute(harness.caller, "unknown-" + "x" * 40, DEVICE)
    with pytest.raises(LinkTokenInvalidError):
        await harness.confirm(now=NOW + LINK_TOKEN_TTL).execute(harness.caller, token, DEVICE)
    with pytest.raises(LinkTokenInvalidError):
        await harness.confirm().execute(harness.caller, token, DEVICE)  # spent by the GETDEL

    assert harness.merge.closed == []


@run_async
async def test_a_foreign_link_token_is_invalid_spent_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    _link_ready(harness)
    token = harness.issue_link(from_user_id=uuid4())

    with caplog.at_level(logging.WARNING, logger=LINK_LOGGER):
        with pytest.raises(LinkTokenInvalidError):
            await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.tokens.hash(token) not in harness.links.saved
    assert any(record.levelno == logging.WARNING for record in caplog.records)
    assert token not in caplog.text


@run_async
async def test_a_target_with_the_same_provider_is_not_allowed_and_nothing_changes() -> None:
    harness = Harness()
    token = _link_ready(harness)
    harness.bind(harness.owner, "google", "synthetic-other-google-sub")

    with pytest.raises(AccountLinkNotAllowedError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.repository.identities[("google", "synthetic-google-sub")][0] == harness.caller
    assert (harness.merge.closed, harness.sessions.revoked, harness.sessions.issued) == ([], [], [])
    assert harness.unit_of_work.rollbacks == 1


@run_async
async def test_a_deletion_pending_target_is_refused() -> None:
    harness = Harness()
    token = _link_ready(harness, owner_status="deletion_requested")

    with pytest.raises(AccountDeletionPendingError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.merge.closed == []


@pytest.mark.parametrize("case", ["owner_deleted", "phone_moved", "caller_has_phone"])
@run_async
async def test_a_link_whose_premise_changed_is_not_allowed(case: str) -> None:
    harness = Harness()
    token = _link_ready(harness)
    if case == "owner_deleted":
        harness.accounts.accounts[harness.owner] = account(harness.owner, status="deleted")
    elif case == "phone_moved":
        del harness.repository.identities[("phone", PHONE)]
    else:
        harness.bind(harness.caller, "phone", "+77010000099")

    with pytest.raises(AccountLinkNotAllowedError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.merge.closed == []


@run_async
async def test_a_refused_merge_is_account_link_not_allowed() -> None:
    harness = Harness(merge=MergeSpy(refuse=True))
    token = _link_ready(harness)

    with pytest.raises(AccountLinkNotAllowedError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.unit_of_work.rollbacks == 1
    assert harness.sessions.revoked == []


@run_async
async def test_a_merge_failure_rolls_back_logs_an_error_and_spends_the_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness(merge=MergeSpy(fail=True))
    token = _link_ready(harness)

    with caplog.at_level(logging.ERROR, logger=LINK_LOGGER):
        with pytest.raises(RuntimeError):
            await harness.confirm().execute(harness.caller, token, DEVICE)

    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)
    assert harness.links.saved == {}
    assert "account_link_failed" in caplog.text


@run_async
async def test_verify_and_confirm_take_the_same_identity_change_lock_of_the_caller() -> None:
    harness = Harness()
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)
    await harness.verify().execute(harness.caller, record.otp_request_id, CODE)
    other = Harness()
    token = _link_ready(other)
    await other.confirm().execute(other.caller, token, DEVICE)

    assert harness.repository.identity_change_locks == [harness.caller]
    assert other.repository.identity_change_locks == [other.caller]
    # Confirm takes it before the identity rows.
    assert other.repository.locked_users == sorted([other.caller, other.owner])


@run_async
async def test_a_caller_with_apple_and_google_moves_both_and_emits_two_events() -> None:
    harness = Harness()
    token = _link_ready(harness)
    harness.bind(harness.caller, "apple", "synthetic-apple-sub")

    await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.repository.identities[("apple", "synthetic-apple-sub")][0] == harness.owner
    assert harness.repository.identities[("google", "synthetic-google-sub")][0] == harness.owner
    assert [(e.name, e.payload["provider"]) for e in harness.outbox.events] == [
        ("auth.identity.linked", "apple"),
        ("auth.identity.linked", "google"),
    ]


@run_async
async def test_confirm_into_a_suspended_account_gives_a_restricted_session() -> None:
    harness = Harness()
    token = _link_ready(harness, owner_status="suspended")

    result = await harness.confirm().execute(harness.caller, token, DEVICE)

    assert result.session_scope.value == "account_restricted"
    assert result.account_restriction is not None
    assert result.account_restriction.status == "suspended"


@run_async
async def test_the_session_uses_the_status_of_a_read_after_the_users_rows_are_locked() -> None:
    harness = Harness()
    token = _link_ready(harness)
    harness.merge.on_close = lambda: harness.accounts.accounts.update(
        {harness.owner: account(harness.owner, status="banned")}
    )

    result = await harness.confirm().execute(harness.caller, token, DEVICE)

    assert result.session_scope.value == "account_restricted"
    assert result.account_restriction is not None
    assert result.account_restriction.status == "banned"


@run_async
async def test_a_deletion_requested_after_the_first_read_is_refused_and_rolled_back() -> None:
    harness = Harness()
    token = _link_ready(harness)
    harness.merge.on_close = lambda: harness.accounts.accounts.update(
        {harness.owner: account(harness.owner, status="deletion_requested")}
    )

    with pytest.raises(AccountDeletionPendingError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.sessions.issued == []
    assert harness.sessions.revoked == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


@run_async
async def test_a_stored_link_token_past_its_expiry_is_invalid_and_spent() -> None:
    harness = Harness()
    token = _link_ready(harness)

    with pytest.raises(LinkTokenInvalidError):
        await harness.confirm(now=NOW + LINK_TOKEN_TTL).execute(harness.caller, token, DEVICE)

    assert harness.links.saved == {}
    assert harness.merge.closed == []


@run_async
async def test_a_failure_before_the_last_step_does_not_revoke_the_callers_sessions() -> None:
    harness = Harness()
    token = _link_ready(harness)

    async def failing_issue(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("synthetic issue failure")

    harness.sessions.issue_session = failing_issue  # type: ignore[method-assign]

    with pytest.raises(RuntimeError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.sessions.revoked == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


@run_async
async def test_a_failed_event_before_the_last_step_does_not_revoke_the_callers_sessions() -> None:
    harness = Harness()
    token = _link_ready(harness)

    async def failing_emit(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("synthetic outbox failure")

    harness.outbox.emit = failing_emit  # type: ignore[method-assign]

    with pytest.raises(RuntimeError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.sessions.issued == [(harness.owner, DEVICE)]
    assert harness.sessions.revoked == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)
