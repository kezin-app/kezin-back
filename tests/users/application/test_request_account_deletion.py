import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import DomainEvent
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.users.application.dto import AccountDeletionDto, RequestAccountDeletionCommand
from app.modules.users.application.use_cases.request_account_deletion import (
    RequestAccountDeletionUseCase,
)
from app.modules.users.domain.entities import (
    ConsentRecord,
    NewAccountDeletion,
    NewAccountHold,
)
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    ConsentMethod,
    ConsentType,
    DeletionReason,
    DeletionSource,
    DeletionStatus,
    UserStatus,
)
from app.modules.users.domain.exceptions import (
    AccountDeletionHoldNotAppliedError,
    AppAccountMissingError,
    DeletionAlreadyRequestedError,
)
from app.modules.users.infrastructure.integrations.weekday_working_day_calendar_reader import (
    WeekdayWorkingDayCalendarReader,
)
from tests.access_state import AccessStateStoreSpy
from tests.users.fakes import (
    AccountDeletionRepositoryFake,
    AccountHoldRepositoryFake,
    ConsentRepositoryFake,
    OutboxSpy,
    SessionServiceSpy,
    SessionWithInfo,
    UnitOfWorkSpy,
)

# A Friday, 17:00 in Asia/Almaty: fifteen weekdays later is Friday 18 December.
NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
DUE_ON = date(2026, 12, 18)
USER_REQUEST = RequestAccountDeletionCommand(reason=DeletionReason.USER_REQUEST)
CONSENT_WITHDRAWN = RequestAccountDeletionCommand(reason=DeletionReason.CONSENT_WITHDRAWN)


def _c5(user_id: UUID, *, granted: bool) -> ConsentRecord:
    return ConsentRecord(
        id=uuid4(),
        user_id=user_id,
        consent_type=ConsentType.C5,
        granted=granted,
        documents=(),
        method=ConsentMethod.SETTINGS,
        recorded_at=NOW - timedelta(days=3),
    )


class FailingWorkingDays(WeekdayWorkingDayCalendarReader):
    async def add_working_days(self, start: datetime, days: int) -> datetime:
        raise DependencyUnavailableError("app_configs")


class UtcWorkingDays(WeekdayWorkingDayCalendarReader):
    """Counts as the interim adapter does, but answers in UTC as another adapter may."""

    async def add_working_days(self, start: datetime, days: int) -> datetime:
        return (await super().add_working_days(start, days)).astimezone(UTC)


class FailingConsents(ConsentRepositoryFake):
    async def insert_consent_record(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("synthetic consent insert failure")


class FailingOutbox(OutboxSpy):
    """Fails on the named event, after recording the earlier ones."""

    def __init__(self, failing_event: str) -> None:
        super().__init__()
        self.failing_event = failing_event

    async def emit(self, event: DomainEvent) -> object:
        if event.name == self.failing_event:
            raise RuntimeError("synthetic outbox failure")
        return await super().emit(event)


class FailingCommit(UnitOfWorkSpy):
    async def commit(self) -> None:
        raise ConnectionError("synthetic commit failure")


class Harness:
    def __init__(self, *, status: UserStatus = UserStatus.ACTIVE, now: datetime = NOW) -> None:
        self.holds = AccountHoldRepositoryFake()
        self.deletions = AccountDeletionRepositoryFake()
        self.consents = ConsentRepositoryFake()
        self.working_days: WeekdayWorkingDayCalendarReader = WeekdayWorkingDayCalendarReader()
        self.outbox = OutboxSpy()
        self.sessions = SessionServiceSpy()
        self.access_state = AccessStateStoreSpy()
        self.session = SessionWithInfo()
        self.unit_of_work = UnitOfWorkSpy()
        self.now = now
        self.user_id = self.holds.add_account(status=status)

    def request(
        self, command: RequestAccountDeletionCommand = USER_REQUEST, *, user_id: UUID | None = None
    ) -> AccountDeletionDto:
        use_case = RequestAccountDeletionUseCase(
            self.holds,
            self.deletions,
            self.consents,
            self.working_days,
            self.outbox,
            cast(Any, self.sessions),
            self.access_state,
            cast(AsyncSession, self.session),
            self.unit_of_work,
            clock=lambda: self.now,
        )
        return asyncio.run(use_case.execute(user_id or self.user_id, command))

    def event_names(self) -> list[str]:
        return [event.name for event in self.outbox.events]

    def status(self) -> UserStatus:
        return self.holds.accounts[self.user_id].derived.status


def test_a_request_blocks_sign_in_and_schedules_the_erasure_in_one_transaction() -> None:
    harness = Harness()

    result = harness.request()

    assert result == AccountDeletionDto(
        status=UserStatus.DELETION_REQUESTED, requested_at=NOW, deletion_due_on=DUE_ON
    )
    (deletion,) = harness.deletions.deletions
    assert (deletion.user_id, deletion.source, deletion.reason, deletion.status) == (
        harness.user_id,
        DeletionSource.USER,
        DeletionReason.USER_REQUEST,
        DeletionStatus.SIGN_IN_BLOCKED,
    )
    assert (deletion.requested_at, deletion.verified_at, deletion.sign_in_blocked_at) == (
        NOW,
        NOW,
        NOW,
    )
    assert deletion.due_on == DUE_ON
    (hold,) = harness.holds.holds
    assert (hold.kind, hold.source, hold.source_ref, hold.starts_at, hold.ends_at) == (
        AccountHoldKind.DELETION,
        AccountHoldSource.USER,
        deletion.id,
        NOW,
        None,
    )
    assert harness.status() is UserStatus.DELETION_REQUESTED
    assert harness.deletions.dates == {harness.user_id: (NOW, DUE_ON)}
    assert harness.sessions.revoked == [(harness.session, harness.user_id, "account_status")]
    assert harness.consents.records == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (1, 0)


def test_the_request_emits_the_deletion_request_then_the_status_change_of_the_hold() -> None:
    harness = Harness()

    harness.request()

    deletion_requested, status_changed = harness.outbox.events
    assert status_changed.name == "users.user.status_changed"
    assert (
        status_changed.payload["previous_status"],
        status_changed.payload["status"],
        status_changed.payload["cause"],
    ) == ("active", "deletion_requested", "deletion_requested")
    assert (deletion_requested.name, deletion_requested.version) == (
        "users.user.deletion_requested",
        1,
    )
    assert deletion_requested.aggregate_id == harness.user_id
    assert deletion_requested.payload == {
        "user_id": harness.user_id,
        "requested_at": NOW,
        "scheduled_for": DUE_ON,
        "reason": "user",
    }


def test_the_authorization_version_is_registered_for_after_the_commit_only() -> None:
    harness = Harness()

    harness.request()

    assert harness.access_state.versions == []
    assert len(harness.session.info["after_commit_callbacks"]) == 1


def test_the_due_date_counts_working_days_from_the_almaty_date_of_the_request() -> None:
    # Sunday 20:00 UTC is already Monday 30 November in Asia/Almaty.
    harness = Harness(now=datetime(2026, 11, 29, 20, 0, tzinfo=UTC))

    result = harness.request()

    assert result.deletion_due_on == date(2026, 12, 21)


def test_the_due_date_is_the_almaty_date_whatever_time_zone_the_calendar_answers_in() -> None:
    # Monday 20:00 UTC is Tuesday 1 December in Asia/Almaty; fifteen weekdays later it is
    # Tuesday 22 December there, while the same instant is still 21 December in UTC.
    harness = Harness(now=datetime(2026, 11, 30, 20, 0, tzinfo=UTC))
    harness.working_days = UtcWorkingDays()

    result = harness.request()

    assert result.deletion_due_on == date(2026, 12, 22)
    assert harness.deletions.deletions[0].due_on == date(2026, 12, 22)


def test_a_c1_withdrawal_also_records_the_consent_and_names_its_source() -> None:
    harness = Harness()

    result = harness.request(CONSENT_WITHDRAWN)

    assert result.status is UserStatus.DELETION_REQUESTED
    (deletion,) = harness.deletions.deletions
    assert (deletion.source, deletion.reason) == (
        DeletionSource.USER,
        DeletionReason.CONSENT_WITHDRAWN,
    )
    (hold,) = harness.holds.holds
    assert (hold.kind, hold.source) == (AccountHoldKind.DELETION, AccountHoldSource.C1_WITHDRAWAL)
    (record,) = harness.consents.records
    assert (record.user_id, record.consent_type, record.granted, record.documents) == (
        harness.user_id,
        ConsentType.C1,
        False,
        (),
    )
    assert (record.method, record.recorded_at) == (ConsentMethod.DELETION, NOW)
    assert harness.event_names() == [
        "users.consent.changed",
        "users.user.deletion_requested",
        "users.user.status_changed",
    ]
    consent_changed, deletion_requested = harness.outbox.events[:2]
    assert consent_changed.payload == {
        "user_id": harness.user_id,
        "consent_type": "c1",
        "granted": False,
        "documents": [],
        "method": "deletion",
        "at": NOW,
    }
    assert deletion_requested.payload["reason"] == "user"


@pytest.mark.parametrize("status", [UserStatus.SUSPENDED, UserStatus.BANNED])
def test_a_suspended_or_banned_account_is_deleted_all_the_same(status: UserStatus) -> None:
    harness = Harness(status=status)
    restricting_kind = (
        AccountHoldKind.BAN if status is UserStatus.BANNED else AccountHoldKind.SUSPENSION
    )
    asyncio.run(
        harness.holds.insert_hold(
            harness.user_id,
            NewAccountHold(
                kind=restricting_kind,
                source=AccountHoldSource.REPORTS_ACTION,
                source_ref=uuid4(),
                starts_at=NOW - timedelta(days=1),
            ),
            NOW,
        )
    )

    result = harness.request()

    assert result.status is UserStatus.DELETION_REQUESTED
    assert harness.status() is UserStatus.DELETION_REQUESTED
    assert harness.outbox.events[-1].payload["previous_status"] == status.value
    assert harness.sessions.revoked == [(harness.session, harness.user_id, "account_status")]


@pytest.mark.parametrize("status", [UserStatus.DELETION_REQUESTED, UserStatus.DELETED])
def test_an_account_already_in_deletion_is_refused_without_writing(status: UserStatus) -> None:
    harness = Harness(status=status)

    with pytest.raises(DeletionAlreadyRequestedError) as raised:
        harness.request()

    assert raised.value.code == "DELETION_ALREADY_REQUESTED"
    assert harness.deletions.deletions == []
    assert harness.holds.holds == []
    assert harness.outbox.events == []
    assert harness.sessions.revoked == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


def test_a_second_request_is_refused_and_changes_nothing() -> None:
    harness = Harness()
    harness.request()

    with pytest.raises(DeletionAlreadyRequestedError):
        harness.request(CONSENT_WITHDRAWN)

    assert len(harness.deletions.deletions) == 1
    assert len(harness.holds.holds) == 1
    assert harness.consents.records == []
    assert len(harness.sessions.revoked) == 1
    assert harness.unit_of_work.commits == 1


def test_an_open_deletion_request_is_refused_before_any_hold() -> None:
    harness = Harness()
    asyncio.run(
        harness.deletions.insert_deletion(
            harness.user_id,
            NewAccountDeletion(
                source=DeletionSource.STAFF,
                reason=DeletionReason.DATA_SUBJECT_REQUEST,
                requested_at=NOW - timedelta(days=1),
                due_on=DUE_ON,
            ),
        )
    )

    with pytest.raises(DeletionAlreadyRequestedError):
        harness.request()

    assert harness.holds.holds == []
    assert harness.status() is UserStatus.ACTIVE
    assert harness.outbox.events == []
    assert harness.sessions.revoked == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


def test_a_c1_withdrawal_against_an_open_deletion_is_refused_before_any_consent_write() -> None:
    harness = Harness()
    asyncio.run(
        harness.deletions.insert_deletion(
            harness.user_id,
            NewAccountDeletion(
                source=DeletionSource.STAFF,
                reason=DeletionReason.DATA_SUBJECT_REQUEST,
                requested_at=NOW - timedelta(days=1),
                due_on=DUE_ON,
            ),
        )
    )

    with pytest.raises(DeletionAlreadyRequestedError):
        harness.request(CONSENT_WITHDRAWN)

    assert harness.consents.records == []
    assert harness.outbox.events == []
    assert harness.holds.holds == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


def test_a_hold_that_changes_no_status_is_a_defect_and_never_committed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    # The hold insert reports a duplicate, so the operation changes no status.
    harness.holds.insert_hold = _refuse_hold  # type: ignore[method-assign]

    with caplog.at_level(logging.WARNING), pytest.raises(AccountDeletionHoldNotAppliedError):
        harness.request()

    assert [(record.levelno, record.getMessage().split()[0]) for record in caplog.records] == [
        (logging.ERROR, "account_deletion_hold_not_applied")
    ]
    assert harness.sessions.revoked == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


async def _refuse_hold(user_id: UUID, hold: NewAccountHold, now: datetime) -> None:
    return None


def test_a_missing_users_row_is_a_defect() -> None:
    harness = Harness()

    with pytest.raises(AppAccountMissingError):
        harness.request(user_id=uuid4())

    assert harness.deletions.deletions == []
    assert harness.unit_of_work.rollbacks == 1


@pytest.mark.parametrize("reason", [DeletionReason.DATA_SUBJECT_REQUEST, DeletionReason.UNDER_AGE])
def test_a_reason_a_user_cannot_give_is_refused_before_any_read(reason: DeletionReason) -> None:
    harness = Harness()

    with pytest.raises(ValueError, match="cannot request a deletion"):
        harness.request(RequestAccountDeletionCommand(reason=reason))

    assert harness.holds.locked == []


def test_a_working_day_calendar_failure_stops_before_the_lock_and_any_write() -> None:
    harness = Harness()
    harness.working_days = FailingWorkingDays()

    with pytest.raises(DependencyUnavailableError):
        harness.request()

    assert harness.holds.locked == []
    assert harness.deletions.deletions == []
    assert harness.holds.holds == []
    assert harness.sessions.revoked == []
    assert harness.unit_of_work.commits == 0


@pytest.mark.parametrize(
    "failing_event",
    ["users.user.status_changed", "users.consent.changed", "users.user.deletion_requested"],
)
def test_a_failure_before_the_commit_rolls_back_and_writes_no_version(failing_event: str) -> None:
    harness = Harness()
    harness.outbox = FailingOutbox(failing_event)

    with pytest.raises(RuntimeError, match="synthetic outbox failure"):
        harness.request(CONSENT_WITHDRAWN)

    assert harness.sessions.revoked == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)
    assert harness.access_state.versions == []


def test_a_failing_consent_insert_revokes_nothing() -> None:
    harness = Harness()
    harness.consents = FailingConsents()

    with pytest.raises(RuntimeError, match="synthetic consent insert failure"):
        harness.request(CONSENT_WITHDRAWN)

    assert harness.sessions.revoked == []
    assert harness.holds.holds == []
    assert harness.outbox.events == []
    assert harness.status() is UserStatus.ACTIVE
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


def test_the_hold_and_its_revocation_come_after_every_other_write() -> None:
    harness = Harness()
    seen: list[tuple[int, int, int]] = []
    revoke = harness.sessions.revoke_all_sessions

    async def recording_revoke(*args: Any) -> int:
        seen.append(
            (
                len(harness.deletions.dates),
                len(harness.consents.records),
                len(harness.outbox.events),
            )
        )
        return await revoke(*args)

    harness.sessions.revoke_all_sessions = recording_revoke  # type: ignore[method-assign]

    harness.request(CONSENT_WITHDRAWN)

    # Dates written, the C1 record stored, and all three events emitted before the revocation.
    assert seen == [(1, 1, 3)]


def test_a_failed_commit_is_rolled_back_and_raised() -> None:
    harness = Harness()
    harness.unit_of_work = FailingCommit()

    with pytest.raises(ConnectionError, match="synthetic commit failure"):
        harness.request()

    assert harness.unit_of_work.rollbacks == 1
    assert harness.access_state.versions == []


@pytest.mark.parametrize("command", [USER_REQUEST, CONSENT_WITHDRAWN])
def test_a_granted_c5_is_withdrawn_before_the_hold_for_both_reasons(
    command: RequestAccountDeletionCommand,
) -> None:
    harness = Harness()
    harness.consents.records.append(_c5(harness.user_id, granted=True))

    harness.request(command)

    latest = harness.consents.latest(harness.user_id, ConsentType.C5)
    assert latest is not None
    assert (latest.granted, latest.documents, latest.method, latest.recorded_at) == (
        False,
        (),
        ConsentMethod.DELETION,
        NOW,
    )
    c5_records = [
        r for r in harness.consents.of(harness.user_id) if r.consent_type is ConsentType.C5
    ]
    assert len(c5_records) == 2
    c5_event = next(
        event
        for event in harness.outbox.events
        if event.name == "users.consent.changed" and event.payload["consent_type"] == "c5"
    )
    assert c5_event.payload == {
        "user_id": harness.user_id,
        "consent_type": "c5",
        "granted": False,
        "documents": [],
        "method": "deletion",
        "at": NOW,
    }


def test_the_c5_withdrawal_comes_after_the_deletion_events_and_before_the_hold() -> None:
    harness = Harness()
    harness.consents.records.append(_c5(harness.user_id, granted=True))

    harness.request(CONSENT_WITHDRAWN)

    # The C1 withdrawal stays before `deletion_requested`; the C5 withdrawal follows it and the
    # hold (with its `status_changed` event and the session revocation) is the last write.
    assert harness.event_names() == [
        "users.consent.changed",
        "users.user.deletion_requested",
        "users.consent.changed",
        "users.user.status_changed",
    ]
    consent_types = [
        event.payload["consent_type"]
        for event in harness.outbox.events
        if event.name == "users.consent.changed"
    ]
    assert consent_types == ["c1", "c5"]


@pytest.mark.parametrize("granted", [False, None])
def test_a_c5_that_is_not_granted_writes_nothing(granted: bool | None) -> None:
    harness = Harness()
    if granted is not None:
        harness.consents.records.append(_c5(harness.user_id, granted=granted))
    before = list(harness.consents.records)

    harness.request()

    assert harness.consents.records == before
    assert "users.consent.changed" not in harness.event_names()


def test_a_failure_after_the_c5_withdrawal_rolls_the_request_back() -> None:
    harness = Harness()
    harness.consents.records.append(_c5(harness.user_id, granted=True))
    harness.outbox = FailingOutbox("users.user.status_changed")

    with pytest.raises(RuntimeError, match="synthetic outbox failure"):
        harness.request()

    assert harness.sessions.revoked == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)
