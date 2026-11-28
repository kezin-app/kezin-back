import asyncio
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.after_commit import run_after_commit
from app.common.exceptions.base import ApplicationError
from app.modules.users.application.operations.apply_account_hold_operation import (
    apply_account_hold,
    recompute_account_status,
)
from app.modules.users.domain.entities import (
    AccountStatusChange,
    DerivedAccountStatus,
    HoldRelease,
    NewAccountHold,
)
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    HoldReleaseCause,
    StatusChangeCause,
    UserStatus,
)
from tests.access_state import AccessStateStoreSpy
from tests.users.fakes import (
    AccountHoldRepositoryFake,
    OutboxSpy,
    SessionServiceSpy,
    SessionWithInfo,
)

NOW = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
OPERATION_LOGGER = "app.common.after_commit"


class FailingAccessState(AccessStateStoreSpy):
    async def set_authorization_version(self, user_id: UUID, version: int) -> None:
        raise ConnectionError("synthetic redis outage")


class Harness:
    def __init__(self, access_state: AccessStateStoreSpy | None = None) -> None:
        self.holds = AccountHoldRepositoryFake()
        self.outbox = OutboxSpy()
        self.sessions = SessionServiceSpy()
        self.access_state = access_state or AccessStateStoreSpy()
        self.session = SessionWithInfo()

    def apply(
        self,
        user_id: UUID,
        *,
        add: NewAccountHold | None = None,
        release: HoldRelease | None = None,
        cause: StatusChangeCause = StatusChangeCause.MODERATION_APPLIED,
        now: datetime = NOW,
    ) -> AccountStatusChange | None:
        return asyncio.run(
            apply_account_hold(
                self.holds,
                self.outbox,
                cast(Any, self.sessions),
                self.access_state,
                cast(AsyncSession, self.session),
                user_id=user_id,
                add=add,
                release=release,
                cause=cause,
                now=now,
            )
        )

    def recompute(
        self,
        user_id: UUID,
        *,
        cause: StatusChangeCause = StatusChangeCause.DELETION_REQUESTED,
        now: datetime = NOW,
    ) -> AccountStatusChange | None:
        return asyncio.run(
            recompute_account_status(
                self.holds,
                self.outbox,
                cast(Any, self.sessions),
                self.access_state,
                cast(AsyncSession, self.session),
                user_id=user_id,
                cause=cause,
                now=now,
            )
        )

    def set_deleted_at(self, user_id: UUID, deleted_at: datetime) -> None:
        self.holds.accounts[user_id] = replace(self.holds.accounts[user_id], deleted_at=deleted_at)

    def commit(self) -> None:
        asyncio.run(run_after_commit(cast(AsyncSession, self.session)))

    def status(self, user_id: UUID) -> DerivedAccountStatus:
        return self.holds.accounts[user_id].derived

    def version(self, user_id: UUID) -> int:
        return self.holds.accounts[user_id].authorization_version


def _suspension(source_ref: UUID, *, days: int = 7, reason_code: str = "P3") -> NewAccountHold:
    return NewAccountHold(
        kind=AccountHoldKind.SUSPENSION,
        source=AccountHoldSource.REPORTS_ACTION,
        source_ref=source_ref,
        starts_at=NOW,
        ends_at=NOW + timedelta(days=days),
        reason_code=reason_code,
        case_id=uuid4(),
    )


def _ban(source_ref: UUID) -> NewAccountHold:
    return NewAccountHold(
        kind=AccountHoldKind.BAN,
        source=AccountHoldSource.REPORTS_ACTION,
        source_ref=source_ref,
        starts_at=NOW,
        reason_code="P9",
    )


def _deletion() -> NewAccountHold:
    return NewAccountHold(
        kind=AccountHoldKind.DELETION,
        source=AccountHoldSource.USER,
        source_ref=uuid4(),
        starts_at=NOW,
    )


def _release(source_ref: UUID) -> HoldRelease:
    return HoldRelease(source_ref=source_ref, release_cause=HoldReleaseCause.MODERATION_REVERTED)


def test_a_suspension_suspends_bumps_the_version_and_emits_once() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()
    hold = _suspension(uuid4())

    change = harness.apply(user_id, add=hold)

    assert change is not None
    assert harness.status(user_id) == DerivedAccountStatus(
        UserStatus.SUSPENDED, hold.ends_at, "P3", hold.case_id
    )
    assert harness.version(user_id) == 2
    (event,) = harness.outbox.events
    assert (event.name, event.version, event.aggregate_id) == (
        "users.user.status_changed",
        2,
        user_id,
    )
    assert event.payload == {
        "user_id": user_id,
        "status": "suspended",
        "previous_status": "active",
        "cause": "moderation_applied",
        "status_until": hold.ends_at,
        "reason_code": "P3",
        "case_id": hold.case_id,
        "at": NOW,
    }
    assert harness.sessions.revoked == []


def test_the_redis_version_is_written_only_after_the_commit() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()

    harness.apply(user_id, add=_suspension(uuid4()))

    assert harness.access_state.versions == []
    harness.commit()
    assert harness.access_state.versions == [(user_id, 2)]


def test_a_failed_redis_write_after_the_commit_is_logged_and_swallowed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness(FailingAccessState())
    user_id = harness.holds.add_account()
    harness.apply(user_id, add=_suspension(uuid4()))

    with caplog.at_level(logging.WARNING, logger=OPERATION_LOGGER):
        harness.commit()

    (record,) = [r for r in caplog.records if r.name == OPERATION_LOGGER]
    assert record.levelno == logging.WARNING
    assert record.getMessage().startswith("authorization_version_write_failed")


def test_a_ban_over_a_suspension_bans_and_releasing_it_leaves_the_suspension() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()
    ban_ref = uuid4()
    harness.apply(user_id, add=_suspension(uuid4()))

    harness.apply(user_id, add=_ban(ban_ref))
    assert harness.status(user_id).status == UserStatus.BANNED

    change = harness.apply(
        user_id, release=_release(ban_ref), cause=StatusChangeCause.MODERATION_REVERTED
    )

    assert change is not None
    assert (change.previous_status, change.derived.status) == (
        UserStatus.BANNED,
        UserStatus.SUSPENDED,
    )
    assert harness.status(user_id).status_reason_code == "P3"
    assert [event.payload["status"] for event in harness.outbox.events] == [
        "suspended",
        "banned",
        "suspended",
    ]


def test_a_deletion_outranks_a_suspension_and_its_release_changes_nothing() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()
    suspension_ref = uuid4()
    harness.apply(user_id, add=_suspension(suspension_ref))

    deleted = harness.apply(user_id, add=_deletion(), cause=StatusChangeCause.DELETION_REQUESTED)
    version = harness.version(user_id)
    released = harness.apply(
        user_id, release=_release(suspension_ref), cause=StatusChangeCause.MODERATION_REVERTED
    )

    assert deleted is not None and deleted.derived.status == UserStatus.DELETION_REQUESTED
    assert released is None
    assert harness.status(user_id).status == UserStatus.DELETION_REQUESTED
    assert harness.version(user_id) == version
    assert [event.payload["status"] for event in harness.outbox.events] == [
        "suspended",
        "deletion_requested",
    ]


def test_a_new_deletion_requested_status_revokes_every_session_in_the_same_session() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()

    harness.apply(user_id, add=_deletion(), cause=StatusChangeCause.DELETION_REQUESTED)

    assert harness.sessions.revoked == [(harness.session, user_id, "account_status")]


def test_a_release_of_a_hold_that_does_not_decide_changes_nothing() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()
    suspension_ref = uuid4()
    harness.apply(user_id, add=_suspension(suspension_ref))
    harness.apply(user_id, add=_ban(uuid4()))
    before = (harness.status(user_id), harness.version(user_id), len(harness.outbox.events))
    harness.commit()

    change = harness.apply(
        user_id, release=_release(suspension_ref), cause=StatusChangeCause.MODERATION_REVERTED
    )
    harness.commit()

    assert change is None
    assert (harness.status(user_id), harness.version(user_id), len(harness.outbox.events)) == (
        before
    )
    assert harness.access_state.versions == [(user_id, 2), (user_id, 3)]


def test_a_redelivered_hold_is_a_no_op() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()
    source_ref = uuid4()
    harness.apply(user_id, add=_suspension(source_ref))

    assert harness.apply(user_id, add=_suspension(source_ref)) is None
    assert harness.version(user_id) == 2
    assert len(harness.outbox.events) == 1


def test_a_deletion_hold_is_never_released() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()
    deletion = _deletion()
    assert deletion.source_ref is not None
    harness.apply(user_id, add=deletion, cause=StatusChangeCause.DELETION_REQUESTED)

    change = harness.apply(
        user_id, release=_release(deletion.source_ref), cause=StatusChangeCause.MODERATION_REVERTED
    )

    assert change is None
    assert harness.status(user_id).status == UserStatus.DELETION_REQUESTED


def test_a_longer_suspension_updates_the_end_without_a_status_change() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()
    harness.apply(user_id, add=_suspension(uuid4(), days=3))
    longer = _suspension(uuid4(), days=30, reason_code="P4")

    change = harness.apply(user_id, add=longer, now=NOW + timedelta(minutes=1))

    assert change is None
    assert harness.status(user_id).status_until == longer.ends_at
    assert harness.version(user_id) == 3
    assert len(harness.outbox.events) == 1


def test_an_unknown_user_is_refused_before_any_write() -> None:
    harness = Harness()

    with pytest.raises(ApplicationError) as raised:
        harness.apply(uuid4(), add=_suspension(uuid4()))

    assert raised.value.code == "USER_NOT_FOUND"
    assert harness.holds.holds == []


@pytest.mark.parametrize("both", [True, False])
def test_exactly_one_of_add_or_release_is_required(both: bool) -> None:
    harness = Harness()
    user_id = harness.holds.add_account()
    source_ref = uuid4()

    with pytest.raises(ValueError):
        harness.apply(
            user_id,
            add=_suspension(source_ref) if both else None,
            release=_release(source_ref) if both else None,
        )


# --- recompute_account_status: a change of `deleted_at`, no hold added or released ------------


def test_a_recompute_after_the_erasure_derives_deleted_bumps_and_emits() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()
    harness.apply(user_id, add=_deletion(), cause=StatusChangeCause.DELETION_REQUESTED)
    harness.commit()
    holds_before = list(harness.holds.holds)
    harness.set_deleted_at(user_id, NOW)

    change = harness.recompute(user_id)

    assert change is not None
    assert (change.previous_status, change.derived.status) == (
        UserStatus.DELETION_REQUESTED,
        UserStatus.DELETED,
    )
    assert harness.status(user_id) == DerivedAccountStatus(UserStatus.DELETED, None, None, None)
    assert harness.version(user_id) == 3
    assert harness.holds.holds == holds_before
    event = harness.outbox.events[-1]
    assert (event.name, event.version, event.aggregate_id) == (
        "users.user.status_changed",
        2,
        user_id,
    )
    assert event.payload == {
        "user_id": user_id,
        "status": "deleted",
        "previous_status": "deletion_requested",
        "cause": "deletion_requested",
        "status_until": None,
        "reason_code": None,
        "case_id": None,
        "at": NOW,
    }
    # Only the deletion request revoked the sessions; the erasure revokes nothing more.
    assert len(harness.sessions.revoked) == 1


def test_a_recompute_writes_the_version_to_redis_only_after_the_commit() -> None:
    harness = Harness()
    user_id = harness.holds.add_account(status=UserStatus.DELETION_REQUESTED)
    harness.set_deleted_at(user_id, NOW)

    harness.recompute(user_id)

    assert harness.access_state.versions == []
    harness.commit()
    assert harness.access_state.versions == [(user_id, 2)]


def test_a_recompute_that_changes_nothing_writes_nothing() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()

    change = harness.recompute(user_id)

    assert change is None
    assert harness.version(user_id) == 1
    assert harness.outbox.events == []
    assert harness.holds.derived_writes == []
    harness.commit()
    assert harness.access_state.versions == []


def test_a_recompute_locks_the_users_row_and_refuses_an_unknown_user() -> None:
    harness = Harness()
    user_id = harness.holds.add_account()

    harness.recompute(user_id)

    assert harness.holds.locked == [[user_id]]
    with pytest.raises(ApplicationError) as raised:
        harness.recompute(uuid4())
    assert raised.value.code == "USER_NOT_FOUND"
