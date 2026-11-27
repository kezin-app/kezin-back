import asyncio
import logging
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.account_merge import AccountMergeNotAllowed
from app.modules.users.application.use_cases.close_provisional_account import (
    CloseProvisionalAccountUseCase,
)
from app.modules.users.domain.entities import NewAccountHold
from app.modules.users.domain.enums import AccountHoldKind, AccountHoldSource, UserRole, UserStatus
from tests.access_state import AccessStateStoreSpy
from tests.users.fakes import (
    AccountHoldRepositoryFake,
    OutboxSpy,
    SessionServiceSpy,
    SessionWithInfo,
)

NOW = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)


class Harness:
    def __init__(self) -> None:
        self.holds = AccountHoldRepositoryFake()
        self.outbox = OutboxSpy()
        self.sessions = SessionServiceSpy()

    def close(self, user_id: UUID, merged_into_user_id: UUID) -> None:
        use_case = CloseProvisionalAccountUseCase(
            self.holds,
            self.outbox,
            cast(Any, self.sessions),
            AccessStateStoreSpy(),
            cast(AsyncSession, SessionWithInfo()),
            clock=lambda: NOW,
        )
        asyncio.run(use_case.execute(user_id, merged_into_user_id))


def test_the_provisional_account_gets_a_merge_hold_and_both_events() -> None:
    harness = Harness()
    provisional = harness.holds.add_account()
    target = harness.holds.add_account()

    harness.close(provisional, target)

    assert harness.holds.locked[0] == sorted([provisional, target])
    (hold,) = harness.holds.holds
    assert (hold.user_id, hold.kind, hold.source_ref) == (
        provisional,
        AccountHoldKind.MERGE,
        target,
    )
    assert harness.holds.accounts[provisional].derived.status == UserStatus.DELETED
    assert harness.holds.accounts[target].derived.status == UserStatus.ACTIVE
    status_changed, merged = harness.outbox.events
    assert (status_changed.payload["status"], status_changed.payload["cause"]) == (
        "deleted",
        "merge",
    )
    assert merged.name == "users.user.merged"
    assert merged.payload == {
        "user_id": provisional,
        "merged_into_user_id": target,
        "merged_at": NOW,
    }
    assert harness.sessions.revoked == []


def test_a_deletion_pending_target_is_accepted() -> None:
    harness = Harness()
    provisional = harness.holds.add_account()
    target = harness.holds.add_account(status=UserStatus.DELETION_REQUESTED)

    harness.close(provisional, target)

    assert harness.holds.accounts[provisional].derived.status == UserStatus.DELETED


def test_two_provisional_accounts_may_merge_into_one_account() -> None:
    harness = Harness()
    target = harness.holds.add_account()
    first, second = harness.holds.add_account(), harness.holds.add_account()

    harness.close(first, target)
    harness.close(second, target)

    assert {hold.user_id for hold in harness.holds.holds} == {first, second}


@pytest.mark.parametrize(
    "case",
    [
        "same_account",
        "unknown_provisional",
        "unknown_target",
        "provisional_suspended",
        "provisional_staff",
        "provisional_deleted",
        "target_deleted",
    ],
)
def test_a_merge_that_is_not_allowed_is_refused_without_writing(case: str) -> None:
    harness = Harness()
    provisional = harness.holds.add_account(
        status={
            "provisional_suspended": UserStatus.SUSPENDED,
            "provisional_deleted": UserStatus.DELETED,
        }.get(case, UserStatus.ACTIVE),
        role=UserRole.SUPPORT if case == "provisional_staff" else UserRole.USER,
    )
    target = harness.holds.add_account(
        status=UserStatus.DELETED if case == "target_deleted" else UserStatus.ACTIVE
    )
    arguments = {
        "same_account": (provisional, provisional),
        "unknown_provisional": (uuid4(), target),
        "unknown_target": (provisional, uuid4()),
    }.get(case, (provisional, target))

    with pytest.raises(AccountMergeNotAllowed):
        harness.close(*arguments)

    assert harness.holds.holds == []
    assert harness.outbox.events == []


def test_a_merge_hold_that_is_not_added_is_logged_and_refused(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    provisional = harness.holds.add_account()
    target = harness.holds.add_account()
    asyncio.run(
        harness.holds.insert_hold(
            provisional,
            NewAccountHold(
                kind=AccountHoldKind.MERGE,
                source=AccountHoldSource.MERGE,
                source_ref=uuid4(),
                starts_at=NOW,
            ),
            NOW,
        )
    )

    with caplog.at_level(logging.WARNING), pytest.raises(AccountMergeNotAllowed):
        harness.close(provisional, target)

    assert [record.getMessage().split()[0] for record in caplog.records] == [
        "account_merge_hold_not_added"
    ]
    assert harness.outbox.events == []
