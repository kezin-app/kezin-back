import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.users.application.use_cases.request_data_export import RequestDataExportUseCase
from app.modules.users.domain.enums import DataExportSource, DataExportStatus
from app.modules.users.infrastructure.integrations.weekday_working_day_calendar_reader import (
    WeekdayWorkingDayCalendarReader,
)
from tests.users.fakes import DataExportRepositoryFake, OutboxSpy, UnitOfWorkSpy, make_data_export

# A Friday, 17:00 in Asia/Almaty: fifteen weekdays later is Friday 18 December.
NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
DUE_ON = date(2026, 12, 18)
USER_ID = uuid4()


class FailingOutbox(OutboxSpy):
    async def emit(self, event: Any) -> object:
        raise RuntimeError("synthetic outbox failure")


class FailingWorkingDays(WeekdayWorkingDayCalendarReader):
    async def add_working_days(self, start: datetime, days: int) -> datetime:
        raise DependencyUnavailableError("app_configs")


def _use_case(
    exports: DataExportRepositoryFake,
    outbox: OutboxSpy,
    unit_of_work: UnitOfWorkSpy,
    *,
    working_days: WeekdayWorkingDayCalendarReader | None = None,
) -> RequestDataExportUseCase:
    return RequestDataExportUseCase(
        exports,
        working_days or WeekdayWorkingDayCalendarReader(),
        outbox,
        unit_of_work,
        clock=lambda: NOW,
    )


def test_the_first_request_creates_a_preparing_export_and_asks_for_the_build() -> None:
    exports, outbox, unit_of_work = DataExportRepositoryFake(), OutboxSpy(), UnitOfWorkSpy()

    result = asyncio.run(_use_case(exports, outbox, unit_of_work).execute(USER_ID))

    (stored,) = exports.exports.values()
    assert result.is_new is True
    assert (stored.user_id, stored.source, stored.status, stored.attempts) == (
        USER_ID,
        DataExportSource.USER,
        DataExportStatus.PREPARING,
        0,
    )
    assert (stored.requested_at, stored.due_on) == (NOW, DUE_ON)
    assert result.export.export_id == stored.id
    assert result.export.status is DataExportStatus.PREPARING
    assert (result.export.ready_at, result.export.link_expires_at) == (None, None)
    assert result.export.next_request_available_at == NOW + timedelta(hours=24)
    (job,) = outbox.job_requests
    assert (job.job_name, dict(job.args), job.schedule_at, job.queueing_lock) == (
        "users.build_data_export",
        {"export_id": stored.id},
        None,
        f"users.build_data_export:{stored.id}:1",
    )
    (event,) = outbox.events
    assert event.name == "users.export.requested"
    assert event.payload["request_id"] == event.payload["export_id"] == stored.id
    assert (event.payload["user_id"], event.payload["due_on"]) == (USER_ID, DUE_ON)
    assert exports.locked_users == [USER_ID]
    assert (unit_of_work.commits, unit_of_work.rollbacks) == (1, 0)


@pytest.mark.parametrize("status", list(DataExportStatus))
def test_a_request_within_24_hours_returns_the_existing_export(status: DataExportStatus) -> None:
    existing = make_data_export(
        user_id=USER_ID, status=status, requested_at=NOW - timedelta(hours=3)
    )
    exports, outbox, unit_of_work = DataExportRepositoryFake(existing), OutboxSpy(), UnitOfWorkSpy()

    result = asyncio.run(_use_case(exports, outbox, unit_of_work).execute(USER_ID))

    assert result.is_new is False
    assert result.export.export_id == existing.id
    assert result.export.status is status
    assert result.export.next_request_available_at == NOW + timedelta(hours=21)
    assert list(exports.exports) == [existing.id]
    assert (outbox.job_requests, outbox.events) == ([], [])
    assert unit_of_work.commits == 0


def test_a_request_after_24_hours_creates_a_new_export() -> None:
    old = make_data_export(
        user_id=USER_ID, status=DataExportStatus.EXPIRED, requested_at=NOW - timedelta(hours=25)
    )
    exports, outbox, unit_of_work = DataExportRepositoryFake(old), OutboxSpy(), UnitOfWorkSpy()

    result = asyncio.run(_use_case(exports, outbox, unit_of_work).execute(USER_ID))

    assert result.is_new is True
    assert result.export.export_id != old.id
    assert len(exports.exports) == 2
    assert len(outbox.job_requests) == len(outbox.events) == 1
    assert unit_of_work.commits == 1


def test_another_users_export_does_not_block_the_request() -> None:
    other = make_data_export(requested_at=NOW - timedelta(hours=1))
    exports, outbox, unit_of_work = DataExportRepositoryFake(other), OutboxSpy(), UnitOfWorkSpy()

    result = asyncio.run(_use_case(exports, outbox, unit_of_work).execute(USER_ID))

    assert result.is_new is True
    assert result.export.export_id != other.id


def test_a_failure_rolls_the_request_back() -> None:
    exports, unit_of_work = DataExportRepositoryFake(), UnitOfWorkSpy()

    with pytest.raises(RuntimeError):
        asyncio.run(_use_case(exports, FailingOutbox(), unit_of_work).execute(USER_ID))

    assert (unit_of_work.commits, unit_of_work.rollbacks) == (0, 1)


class RecordingWorkingDays(WeekdayWorkingDayCalendarReader):
    def __init__(self) -> None:
        self.starts: list[datetime] = []

    async def add_working_days(self, start: datetime, days: int) -> datetime:
        self.starts.append(start)
        return await super().add_working_days(start, days)


def test_the_due_date_is_counted_once_from_the_time_of_the_request() -> None:
    exports, outbox, unit_of_work = DataExportRepositoryFake(), OutboxSpy(), UnitOfWorkSpy()
    calendar = RecordingWorkingDays()

    asyncio.run(_use_case(exports, outbox, unit_of_work, working_days=calendar).execute(USER_ID))

    assert calendar.starts == [NOW]


def test_a_request_within_24_hours_does_not_ask_the_calendar() -> None:
    existing = make_data_export(user_id=USER_ID, requested_at=NOW - timedelta(hours=3))
    exports, outbox, unit_of_work = DataExportRepositoryFake(existing), OutboxSpy(), UnitOfWorkSpy()

    result = asyncio.run(
        _use_case(exports, outbox, unit_of_work, working_days=FailingWorkingDays()).execute(USER_ID)
    )

    assert result.is_new is False


def test_an_unavailable_calendar_fails_closed_before_anything_is_written() -> None:
    exports, outbox, unit_of_work = DataExportRepositoryFake(), OutboxSpy(), UnitOfWorkSpy()
    use_case = _use_case(exports, outbox, unit_of_work, working_days=FailingWorkingDays())

    with pytest.raises(DependencyUnavailableError):
        asyncio.run(use_case.execute(USER_ID))

    assert exports.exports == {}
    assert (unit_of_work.commits, unit_of_work.rollbacks) == (0, 1)
    assert (outbox.job_requests, outbox.events) == ([], [])
