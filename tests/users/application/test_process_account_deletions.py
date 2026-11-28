import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.after_commit import discard_after_commit, run_after_commit
from app.common.contracts.open_matters import OpenMatter
from app.common.events.envelope import DomainEvent
from app.modules.users.application.use_cases.process_account_deletions import (
    ProcessAccountDeletionsUseCase,
)
from app.modules.users.domain.entities import (
    AccountDeletion,
    AccountDeletionsRun,
    HeldScope,
    LegalHold,
)
from app.modules.users.domain.enums import DataExportStatus, DeletionStatus, UserStatus
from app.modules.users.infrastructure.integrations.weekday_working_day_calendar_reader import (
    WeekdayWorkingDayCalendarReader,
)
from tests.access_state import AccessStateStoreSpy
from tests.users.fakes import (
    AccountDeletionRepositoryFake,
    AccountHoldRepositoryFake,
    DataExportRepositoryFake,
    DataExportStorageFake,
    OutboxSpy,
    SessionServiceSpy,
    SessionWithInfo,
    UnitOfWorkSpy,
    make_data_export,
)

# Friday 27 November 2026, 14:00 in Almaty: two working days ahead is Tuesday 1 December.
NOW = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
DUE_LATER = date(2026, 12, 18)
USE_CASE_LOGGER = "app.modules.users.application.use_cases.process_account_deletions"


class OpenMattersFake:
    def __init__(self, holds: AccountHoldRepositoryFake) -> None:
        self.matters: dict[UUID, tuple[OpenMatter, ...]] = {}
        self._holds = holds
        self.locks_before_read: list[list[list[UUID]]] = []

    async def get_open_matters(self, user_id: UUID) -> tuple[OpenMatter, ...]:
        self.locks_before_read.append([list(ids) for ids in self._holds.locked])
        return self.matters.get(user_id, ())


class TransactionUnitOfWork:
    """The unit of work of one request's session: runs or drops its after-commit callbacks."""

    def __init__(self, session: SessionWithInfo, log: list[str], fail_commit: bool) -> None:
        self._session = cast(AsyncSession, session)
        self._log = log
        self._fail_commit = fail_commit

    async def commit(self) -> None:
        if self._fail_commit:
            discard_after_commit(self._session)
            raise ConnectionError("synthetic commit failure")
        self._log.append("commit")
        await run_after_commit(self._session)

    async def rollback(self) -> None:
        self._log.append("rollback")
        discard_after_commit(self._session)


class Harness:
    def __init__(
        self, *, batch_size: int = 100, now: datetime = NOW, deleted_at_is_stored: bool = True
    ) -> None:
        self.holds = AccountHoldRepositoryFake()
        self.deletions = AccountDeletionRepositoryFake(self.holds if deleted_at_is_stored else None)
        self.exports = DataExportRepositoryFake()
        self.storage = DataExportStorageFake()
        self.outbox = OutboxSpy()
        self.sessions = SessionServiceSpy()
        self.access_state = AccessStateStoreSpy()
        self.open_matters = OpenMattersFake(self.holds)
        self.listing = UnitOfWorkSpy()
        self.opened: list[SessionWithInfo] = []
        self.transactions: list[str] = []
        self.idempotency_purged: list[tuple[object, UUID]] = []
        self.failing_users: set[UUID] = set()
        self.fail_commit = False
        self.use_case = ProcessAccountDeletionsUseCase(
            self.deletions,
            self.listing,
            self._new_session,
            holds_for=lambda _session: self.holds,
            deletions_for=lambda _session: self.deletions,
            exports_for=lambda _session: self.exports,
            storage=self.storage,
            outbox_for=lambda _session: self.outbox,
            unit_of_work_for=lambda session: TransactionUnitOfWork(
                cast(SessionWithInfo, session), self.transactions, self.fail_commit
            ),
            delete_idempotency_keys=self._delete_idempotency_keys,
            open_matters=self.open_matters,
            working_days=WeekdayWorkingDayCalendarReader(),
            sessions=cast(Any, self.sessions),
            access_state=self.access_state,
            clock=lambda: now,
            batch_size=batch_size,
        )

    @asynccontextmanager
    async def _new_session(self) -> AsyncIterator[AsyncSession]:
        session = SessionWithInfo()
        self.opened.append(session)
        yield cast(AsyncSession, session)

    async def _delete_idempotency_keys(self, session: AsyncSession, user_id: UUID) -> int:
        if user_id in self.failing_users:
            raise RuntimeError("synthetic failure")
        self.idempotency_purged.append((session, user_id))
        return 2

    def request(self, *, due_on: date = DUE_LATER) -> AccountDeletion:
        user_id = self.holds.add_account(status=UserStatus.DELETION_REQUESTED)
        return self.deletions.add_sign_in_blocked(user_id, due_on=due_on)

    def run(self) -> AccountDeletionsRun:
        return asyncio.run(self.use_case.execute())

    def events(self, name: str) -> list[DomainEvent]:
        return [event for event in self.outbox.events if event.name == name]


def test_a_sign_in_blocked_request_is_erased_and_completed() -> None:
    harness = Harness()
    deletion = harness.request()
    user_id = deletion.user_id

    outcome = harness.run()

    assert outcome == AccountDeletionsRun(
        erased=1, partially_held=0, skipped=0, failed=0, due_soon=0
    )
    account = harness.holds.accounts[user_id]
    assert account.deleted_at == NOW
    assert account.derived.status is UserStatus.DELETED
    assert account.authorization_version == 2
    assert harness.deletions.cleared == [user_id]
    assert harness.deletions.finished[deletion.id] == (DeletionStatus.COMPLETED, (), NOW)
    assert [event.name for event in harness.outbox.events] == [
        "users.user.status_changed",
        "users.user.deleted",
    ]
    assert harness.outbox.events[0].payload["cause"] == "deletion_requested"
    deleted = harness.outbox.events[1]
    assert (deleted.version, deleted.aggregate_id) == (2, user_id)
    assert deleted.payload == {"user_id": user_id, "deleted_at": NOW, "held_scopes": []}
    assert harness.sessions.revoked == []


def test_the_status_becomes_deleted_before_the_personal_fields_are_cleared() -> None:
    harness = Harness()
    harness.request()

    harness.run()

    # The fake refuses `clear_personal_fields` unless the status is already `deleted`.
    assert harness.deletions.steps == [
        "list",
        "set_deleted_at",
        "clear_personal_fields",
        "finish_deletion",
    ]


def test_every_request_runs_in_its_own_session_and_transaction() -> None:
    harness = Harness()
    first = harness.request(due_on=date(2026, 12, 10))
    second = harness.request(due_on=date(2026, 12, 11))

    harness.run()

    assert len(harness.opened) == 2
    assert harness.transactions == ["commit", "commit"]
    # The job's own session only lists: its transaction ends before a request is erased.
    assert (harness.listing.rollbacks, harness.listing.commits) == (1, 0)
    assert [session for session, _user_id in harness.idempotency_purged] == harness.opened
    assert [user_id for _session, user_id in harness.idempotency_purged] == [
        first.user_id,
        second.user_id,
    ]


def test_the_authorization_version_reaches_redis_only_after_that_requests_commit() -> None:
    harness = Harness()
    deletion = harness.request()

    harness.run()

    assert harness.access_state.versions == [(deletion.user_id, 2)]


def test_a_failed_commit_writes_no_version_and_counts_as_failed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    harness.fail_commit = True
    deletion = harness.request()

    with caplog.at_level(logging.ERROR, logger=USE_CASE_LOGGER):
        outcome = harness.run()

    assert (outcome.erased, outcome.failed) == (0, 1)
    assert harness.access_state.versions == []
    assert harness.transactions == ["rollback"]
    assert f"account_erasure_failed user_id={deletion.user_id}" in caplog.text


def test_a_legal_hold_leaves_the_request_partially_held() -> None:
    harness = Harness()
    deletion = harness.request()
    message_id = uuid4()
    hold = LegalHold(
        id=uuid4(), held_module="chats", held_object_type="message", held_object_ids=(message_id,)
    )
    harness.deletions.legal_holds[deletion.user_id] = [hold]

    outcome = harness.run()

    scope = HeldScope(
        hold_id=hold.id, module="chats", object_type="message", object_ids=(message_id,)
    )
    assert (outcome.erased, outcome.partially_held) == (0, 1)
    assert harness.deletions.finished[deletion.id] == (
        DeletionStatus.PARTIALLY_HELD,
        (scope,),
        None,
    )
    (deleted,) = harness.events("users.user.deleted")
    assert deleted.payload["held_scopes"] == [
        {
            "hold_id": hold.id,
            "module": "chats",
            "object_type": "message",
            "object_ids": [message_id],
        }
    ]
    # The personal data is erased all the same; only the held scope stays.
    assert harness.deletions.cleared == [deletion.user_id]
    assert harness.holds.accounts[deletion.user_id].derived.status is UserStatus.DELETED


def test_an_open_matter_is_held_under_its_case_id() -> None:
    harness = Harness()
    deletion = harness.request()
    matter = OpenMatter(case_id=uuid4(), module="media", object_type="media", object_ids=())
    harness.open_matters.matters[deletion.user_id] = (matter,)

    harness.run()

    (deleted,) = harness.events("users.user.deleted")
    assert deleted.payload["held_scopes"] == [
        {"hold_id": matter.case_id, "module": "media", "object_type": "media", "object_ids": []}
    ]
    assert harness.deletions.status_of(deletion.id) is DeletionStatus.PARTIALLY_HELD


def test_an_auth_scope_is_dropped_and_the_request_completes() -> None:
    harness = Harness()
    deletion = harness.request()
    harness.deletions.legal_holds[deletion.user_id] = [
        LegalHold(
            id=uuid4(), held_module="auth", held_object_type="session", held_object_ids=(uuid4(),)
        )
    ]

    harness.run()

    (deleted,) = harness.events("users.user.deleted")
    assert deleted.payload["held_scopes"] == []
    assert harness.deletions.finished[deletion.id] == (DeletionStatus.COMPLETED, (), NOW)


def test_a_second_run_emits_no_second_event() -> None:
    harness = Harness()
    harness.request()

    harness.run()
    second = harness.run()

    assert second == AccountDeletionsRun(
        erased=0, partially_held=0, skipped=0, failed=0, due_soon=0
    )
    assert len(harness.events("users.user.deleted")) == 1
    assert len(harness.opened) == 1


def test_a_partially_held_request_is_never_processed_again() -> None:
    harness = Harness()
    deletion = harness.request()
    harness.deletions.legal_holds[deletion.user_id] = [
        LegalHold(id=uuid4(), held_module="chats", held_object_type="message", held_object_ids=())
    ]

    harness.run()
    harness.run()

    assert len(harness.events("users.user.deleted")) == 1


def test_a_request_another_worker_holds_or_finished_is_left_untouched() -> None:
    harness = Harness()
    deletion = harness.request()
    harness.deletions.locked_elsewhere.add(deletion.id)

    outcome = harness.run()

    assert (outcome.erased, outcome.skipped) == (0, 1)
    assert harness.outbox.events == []
    assert harness.deletions.cleared == []
    assert harness.deletions.finished == {}
    assert harness.idempotency_purged == []
    assert harness.holds.accounts[deletion.user_id].deleted_at is None
    assert harness.access_state.versions == []


def test_one_failing_request_is_logged_and_does_not_stop_the_others(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    failing = harness.request(due_on=date(2026, 12, 10))
    healthy = harness.request(due_on=date(2026, 12, 11))
    harness.failing_users.add(failing.user_id)

    with caplog.at_level(logging.ERROR, logger=USE_CASE_LOGGER):
        outcome = harness.run()

    assert (outcome.erased, outcome.failed) == (1, 1)
    assert harness.transactions == ["rollback", "commit"]
    assert harness.deletions.status_of(failing.id) is DeletionStatus.SIGN_IN_BLOCKED
    assert harness.deletions.status_of(healthy.id) is DeletionStatus.COMPLETED
    assert harness.access_state.versions == [(healthy.user_id, 2)]
    (record,) = [item for item in caplog.records if item.levelno == logging.ERROR]
    assert record.getMessage() == (
        f"account_erasure_failed user_id={failing.user_id} deletion_id={failing.id} "
        "error=RuntimeError"
    )


def test_requests_are_processed_in_batches_oldest_due_date_first() -> None:
    harness = Harness(batch_size=2)
    days = [date(2026, 12, 14), date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 9)]
    requests = [harness.request(due_on=day) for day in days]
    blocked = min(requests, key=lambda item: item.due_on)
    harness.failing_users.add(blocked.user_id)

    outcome = harness.run()

    # The failing request stays `sign_in_blocked` and is not listed a second time in this run.
    assert (outcome.erased, outcome.failed) == (3, 1)
    assert [user_id for _session, user_id in harness.idempotency_purged] == [
        item.user_id for item in sorted(requests, key=lambda item: item.due_on)[1:]
    ]
    assert harness.deletions.steps.count("list") == 3
    assert harness.listing.rollbacks == 3


@pytest.mark.parametrize(
    ("due_on", "expected"),
    [
        (date(2026, 11, 30), True),  # one working day ahead
        (date(2026, 12, 1), True),  # two working days ahead
        (date(2026, 11, 20), True),  # overdue
        (date(2026, 12, 2), False),  # three working days ahead
    ],
)
def test_a_request_within_two_working_days_of_its_due_date_is_reported(
    due_on: date, expected: bool, caplog: pytest.LogCaptureFixture
) -> None:
    harness = Harness()
    deletion = harness.request(due_on=due_on)

    with caplog.at_level(logging.WARNING, logger=USE_CASE_LOGGER):
        outcome = harness.run()

    warnings = [item.getMessage() for item in caplog.records if item.levelno == logging.WARNING]
    assert outcome.due_soon == int(expected)
    assert warnings == (
        [f"account_deletion_due_soon user_id={deletion.user_id} due_on={due_on}"]
        if expected
        else []
    )


def test_the_due_soon_horizon_is_an_almaty_date() -> None:
    # 20:00 UTC on Friday is already Saturday in Almaty: two working days ahead is Tuesday.
    harness = Harness(now=NOW + timedelta(hours=11))
    harness.request(due_on=date(2026, 12, 1))
    harness.request(due_on=date(2026, 12, 2))

    assert harness.run().due_soon == 1


def test_the_users_row_is_locked_before_the_holds_are_read() -> None:
    harness = Harness()
    deletion = harness.request()

    harness.run()

    assert harness.open_matters.locks_before_read[0][0] == [deletion.user_id]


@pytest.mark.parametrize("deleted_at", [None, NOW - timedelta(days=3)])
def test_a_request_of_an_already_deleted_account_is_closed_without_touching_it(
    deleted_at: datetime | None,
) -> None:
    harness = Harness()
    user_id = harness.holds.add_account(
        status=UserStatus.DELETED if deleted_at is None else UserStatus.DELETION_REQUESTED,
        deleted_at=deleted_at,
    )
    deletion = harness.deletions.add_sign_in_blocked(user_id, due_on=DUE_LATER)
    before = harness.holds.accounts[user_id]

    outcome = harness.run()

    assert (outcome.erased, outcome.skipped, outcome.failed) == (0, 1, 0)
    assert harness.deletions.finished[deletion.id] == (DeletionStatus.COMPLETED, (), NOW)
    assert harness.holds.accounts[user_id] == before
    assert harness.outbox.events == []
    assert harness.deletions.cleared == []
    assert harness.idempotency_purged == []
    assert harness.access_state.versions == []
    assert harness.transactions == ["commit"]
    assert "set_deleted_at" not in harness.deletions.steps


def test_a_recompute_that_does_not_report_deleted_is_a_defect_and_rolled_back(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness(deleted_at_is_stored=False)
    deletion = harness.request()

    with caplog.at_level(logging.ERROR, logger=USE_CASE_LOGGER):
        outcome = harness.run()

    assert (outcome.erased, outcome.failed) == (0, 1)
    assert harness.transactions == ["rollback"]
    assert harness.deletions.cleared == []
    assert harness.deletions.finished == {}
    assert harness.events("users.user.deleted") == []
    assert harness.idempotency_purged == []
    assert "error=AccountErasureNotAppliedError" in caplog.text
    assert harness.deletions.status_of(deletion.id) is DeletionStatus.SIGN_IN_BLOCKED


def test_the_run_summary_is_a_warning_only_when_a_request_failed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    harness.request()
    with caplog.at_level(logging.INFO, logger=USE_CASE_LOGGER):
        harness.run()
        failing = harness.request()
        harness.failing_users.add(failing.user_id)
        harness.run()

    summaries = [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.getMessage().startswith("users_account_deletions_processed ")
    ]
    assert summaries == [
        (
            logging.INFO,
            "users_account_deletions_processed erased=1 partially_held=0 skipped=0 failed=0 "
            "due_soon=0",
        ),
        (
            logging.WARNING,
            "users_account_deletions_processed erased=0 partially_held=0 skipped=0 failed=1 "
            "due_soon=0",
        ),
    ]


def _export(user_id: UUID, status: DataExportStatus) -> tuple[Any, str | None]:
    export = make_data_export(user_id=user_id, status=status)
    if status is not DataExportStatus.READY:
        return export, None
    key = f"exports/{user_id}/{export.id}.json"
    ready = replace(
        export,
        object_key=key,
        size_bytes=2,
        ready_at=NOW - timedelta(days=1),
        link_expires_at=NOW + timedelta(days=6),
    )
    return ready, key


def test_the_erasure_expires_the_users_open_exports_and_deletes_their_files() -> None:
    harness = Harness()
    deletion = harness.request()
    ready, key = _export(deletion.user_id, DataExportStatus.READY)
    preparing, _ = _export(deletion.user_id, DataExportStatus.PREPARING)
    already_expired = replace(
        make_data_export(user_id=deletion.user_id, status=DataExportStatus.EXPIRED)
    )
    other, other_key = _export(uuid4(), DataExportStatus.READY)
    for export in (ready, preparing, already_expired, other):
        harness.exports.exports[export.id] = export
    assert key is not None and other_key is not None
    harness.storage.objects[key] = (b"{}", "application/json")
    harness.storage.objects[other_key] = (b"{}", "application/json")

    outcome = harness.run()

    assert outcome.erased == 1
    for export in (ready, preparing):
        stored = harness.exports.exports[export.id]
        assert (stored.status, stored.object_key) == (DataExportStatus.EXPIRED, None)
    assert harness.exports.exports[already_expired.id] == already_expired
    assert harness.exports.exports[other.id] == other
    assert harness.storage.deleted == [key]
    assert list(harness.storage.objects) == [other_key]
    (expired,) = harness.events("users.export.expired")
    assert expired.aggregate_id == ready.id
    assert expired.payload == {
        "export_id": ready.id,
        "request_id": ready.id,
        "user_id": deletion.user_id,
        "at": NOW,
    }
    assert [event.name for event in harness.outbox.events] == [
        "users.user.status_changed",
        "users.export.expired",
        "users.user.deleted",
    ]


def test_an_erasure_without_exports_touches_no_store() -> None:
    harness = Harness()
    harness.request()

    harness.run()

    assert harness.storage.deleted == []
    assert harness.events("users.export.expired") == []


def test_a_store_failure_leaves_the_request_sign_in_blocked_for_the_next_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    deletion = harness.request()
    ready, key = _export(deletion.user_id, DataExportStatus.READY)
    harness.exports.exports[ready.id] = ready
    assert key is not None
    harness.storage.objects[key] = (b"{}", "application/json")
    harness.storage.failing_keys.add(key)

    with caplog.at_level(logging.ERROR, logger=USE_CASE_LOGGER):
        outcome = harness.run()

    assert (outcome.erased, outcome.failed) == (0, 1)
    assert harness.transactions == ["rollback"]
    assert harness.access_state.versions == []
    assert f"account_erasure_failed user_id={deletion.user_id}" in caplog.text
    assert harness.deletions.status_of(deletion.id) is DeletionStatus.SIGN_IN_BLOCKED
    assert harness.events("users.user.deleted") == []
