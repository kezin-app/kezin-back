import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.staff_credentials import StaffAccountState
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.app_configs.application.dto import CalendarDayFilter, UpdateCalendarDayCommand
from app.modules.app_configs.application.use_cases.list_calendar_days import (
    ListCalendarDaysUseCase,
)
from app.modules.app_configs.application.use_cases.update_calendar_day import (
    UpdateCalendarDayUseCase,
)
from app.modules.app_configs.domain.entities import AdminCalendarDayRecord

STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.ADMIN, 1)
EARLIER = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
HOLIDAY = date(2026, 3, 9)
NEW_DAY = date(2026, 3, 10)


class _Log:
    def __init__(self) -> None:
        self.steps: list[str] = []


class _Calendar:
    def __init__(self, log: _Log, rows: dict[date, AdminCalendarDayRecord]) -> None:
        self.log = log
        self.rows = rows
        self.written: dict[str, Any] | None = None
        self.listed: dict[str, Any] | None = None

    async def list_page(
        self,
        *,
        first: date | None,
        last: date | None,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[list[AdminCalendarDayRecord], int]:
        self.listed = {
            "first": first,
            "last": last,
            "sort_key": sort_key,
            "sorting_method": sorting_method,
            "offset": offset,
            "limit": limit,
        }
        rows = sorted(
            (
                row
                for row in self.rows.values()
                if (first is None or row.day >= first) and (last is None or row.day <= last)
            ),
            key=lambda row: row.day,
        )
        return rows[offset : offset + limit], len(rows)

    async def lock(self, day: date) -> AdminCalendarDayRecord | None:
        self.log.steps.append("lock")
        return self.rows.get(day)

    async def upsert(
        self,
        day: date,
        *,
        is_working_day: bool,
        note: str | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminCalendarDayRecord:
        self.log.steps.append("write")
        self.written = {
            "day": day,
            "is_working_day": is_working_day,
            "note": note,
            "staff_id": staff_id,
            "now": now,
        }
        return AdminCalendarDayRecord(day, is_working_day, note, now)


class _AuditService:
    def __init__(self, log: _Log, *, fail: bool = False) -> None:
        self.log = log
        self.fail = fail
        self.entries: list[Any] = []

    async def record_action(self, session: Any, entry: Any) -> UUID:
        self.log.steps.append("audit")
        if self.fail:
            raise RuntimeError("audit insert failed")
        self.entries.append(entry)
        return uuid4()


class _Credentials:
    async def get_staff_accounts(self, ids: Sequence[UUID]) -> Mapping[UUID, StaffAccountState]:
        return {STAFF.user_id: StaffAccountState("s@example.test", "active", False, None)}


class _UnitOfWork:
    def __init__(self, log: _Log) -> None:
        self.log = log

    async def commit(self) -> None:
        self.log.steps.append("commit")

    async def rollback(self) -> None:
        self.log.steps.append("rollback")


def _rows() -> dict[date, AdminCalendarDayRecord]:
    return {HOLIDAY: AdminCalendarDayRecord(HOLIDAY, False, "Holiday", EARLIER)}


def _use_case(
    *, audit_fails: bool = False
) -> tuple[UpdateCalendarDayUseCase, _Log, _Calendar, _AuditService, list[int]]:
    log = _Log()
    calendar = _Calendar(log, _rows())
    service = _AuditService(log, fail=audit_fails)
    audit = AdminAuditContext(
        service=service,  # type: ignore[arg-type]
        session_maker=None,  # type: ignore[arg-type]
        credentials=_Credentials(),  # type: ignore[arg-type]
    )
    clock_reads: list[int] = []

    def clock() -> datetime:
        clock_reads.append(1)
        return NOW

    use_case = UpdateCalendarDayUseCase(
        calendar,
        audit,
        None,  # type: ignore[arg-type]
        _UnitOfWork(log),
        clock=clock,
    )
    return use_case, log, calendar, service, clock_reads


def test_a_new_day_is_inserted_and_audited_with_no_before() -> None:
    use_case, log, calendar, service, clock_reads = _use_case()

    result = asyncio.run(
        use_case.execute(STAFF, NEW_DAY, UpdateCalendarDayCommand(False, "Transfer"))
    )

    assert log.steps == ["lock", "write", "audit", "commit"]
    assert len(clock_reads) == 1
    assert calendar.written == {
        "day": NEW_DAY,
        "is_working_day": False,
        "note": "Transfer",
        "staff_id": STAFF.user_id,
        "now": NOW,
    }
    assert result == AdminCalendarDayRecord(NEW_DAY, False, "Transfer", NOW)
    [entry] = service.entries
    assert entry.action == "app_configs.calendar_day.updated"
    assert entry.module == "app_configs"
    assert entry.object_type == "calendar_day"
    assert entry.object_id is None
    assert entry.reason is None
    assert entry.actor.actor_id == STAFF.user_id
    assert entry.details == {
        "day": "2026-03-10",
        "before": None,
        "after": {"is_working_day": False, "note": "Transfer"},
    }


def test_an_existing_day_is_replaced_and_audited_with_before_and_after() -> None:
    use_case, log, _, service, _ = _use_case()

    result = asyncio.run(use_case.execute(STAFF, HOLIDAY, UpdateCalendarDayCommand(True, None)))

    assert log.steps == ["lock", "write", "audit", "commit"]
    assert (result.is_working_day, result.note, result.updated_at) == (True, None, NOW)
    assert service.entries[0].details == {
        "day": "2026-03-09",
        "before": {"is_working_day": False, "note": "Holiday"},
        "after": {"is_working_day": True, "note": None},
    }


def test_a_day_equal_to_the_weekday_default_is_still_stored() -> None:
    use_case, log, calendar, _, _ = _use_case()
    monday = date(2026, 3, 16)

    asyncio.run(use_case.execute(STAFF, monday, UpdateCalendarDayCommand(True, None)))

    assert log.steps == ["lock", "write", "audit", "commit"]
    assert calendar.written is not None and calendar.written["day"] == monday


def test_a_failing_audit_insert_rolls_the_write_back() -> None:
    use_case, log, *_ = _use_case(audit_fails=True)

    with pytest.raises(RuntimeError):
        asyncio.run(use_case.execute(STAFF, NEW_DAY, UpdateCalendarDayCommand(False, None)))

    assert log.steps == ["lock", "write", "audit", "rollback"]


def test_the_list_passes_the_bounds_and_paging_arguments_through() -> None:
    log = _Log()
    calendar = _Calendar(log, _rows())
    request = PaginationParams(
        page_number=2, limit=5, sorting_method=SortingMethod.ASC, sort_key="day"
    )
    day_filter = CalendarDayFilter(first=date(2026, 3, 1), last=date(2026, 3, 31))

    page = asyncio.run(ListCalendarDaysUseCase(calendar).execute(day_filter, request))

    assert calendar.listed == {
        "first": date(2026, 3, 1),
        "last": date(2026, 3, 31),
        "sort_key": "day",
        "sorting_method": SortingMethod.ASC,
        "offset": 5,
        "limit": 5,
    }
    assert page.items == ()
    assert page.pagination.total_items == 1
    assert log.steps == []


def test_a_bounded_list_returns_only_the_rows_within_the_bounds() -> None:
    log = _Log()
    rows = {
        day: AdminCalendarDayRecord(day, False, None, EARLIER)
        for day in (date(2026, 2, 27), HOLIDAY, date(2026, 3, 14), date(2026, 4, 1))
    }
    calendar = _Calendar(log, rows)
    request = PaginationParams(
        page_number=1, limit=20, sorting_method=SortingMethod.ASC, sort_key="day"
    )
    day_filter = CalendarDayFilter(first=date(2026, 3, 1), last=date(2026, 3, 31))

    page = asyncio.run(ListCalendarDaysUseCase(calendar).execute(day_filter, request))

    assert [item.day for item in page.items] == [HOLIDAY, date(2026, 3, 14)]
    assert page.pagination.total_items == 2


def test_a_failing_rollback_is_logged_and_the_original_error_is_raised(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def failing_rollback(self: _UnitOfWork) -> None:
        self.log.steps.append("rollback")
        raise ConnectionError("synthetic rollback failure")

    monkeypatch.setattr(_UnitOfWork, "rollback", failing_rollback)
    use_case, log, *_ = _use_case(audit_fails=True)

    with pytest.raises(RuntimeError, match="audit insert failed"):
        asyncio.run(use_case.execute(STAFF, NEW_DAY, UpdateCalendarDayCommand(False, None)))

    assert log.steps[-1] == "rollback"
    assert "app_configs_calendar_day_rollback_failed" in caplog.text
