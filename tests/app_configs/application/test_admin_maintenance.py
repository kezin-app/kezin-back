import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.staff_credentials import StaffAccountState
from app.modules.app_configs.application.dto import UpdateMaintenanceWindowCommand
from app.modules.app_configs.application.use_cases.get_maintenance import GetMaintenanceUseCase
from app.modules.app_configs.application.use_cases.update_maintenance import (
    UpdateMaintenanceUseCase,
)
from app.modules.app_configs.domain.entities import AdminMaintenanceWindowRecord
from app.modules.app_configs.domain.exceptions import MaintenanceWindowInvalidError

STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.ADMIN, 1)
EARLIER = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
ALMATY = timezone(timedelta(hours=5))
EMPTY = AdminMaintenanceWindowRecord(starts_at=None, ends_at=None, updated_at=EARLIER)
REASON = "Database upgrade"


class _Log:
    def __init__(self) -> None:
        self.steps: list[str] = []


class _Maintenance:
    def __init__(
        self,
        log: _Log,
        *,
        stored: AdminMaintenanceWindowRecord = EMPTY,
        missing: bool = False,
    ) -> None:
        self.log = log
        self.stored = stored
        self.missing = missing
        self.written: dict[str, Any] | None = None

    async def get(self) -> AdminMaintenanceWindowRecord:
        self.log.steps.append("get")
        if self.missing:
            raise LookupError("app_maintenance_window has no row")
        return self.stored

    async def lock(self) -> AdminMaintenanceWindowRecord:
        self.log.steps.append("lock")
        if self.missing:
            raise LookupError("app_maintenance_window has no row")
        return self.stored

    async def update(self, **values: Any) -> AdminMaintenanceWindowRecord:
        self.log.steps.append("write")
        self.written = dict(values)
        return AdminMaintenanceWindowRecord(
            starts_at=values["starts_at"], ends_at=values["ends_at"], updated_at=values["now"]
        )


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


def _use_case(
    *,
    audit_fails: bool = False,
    missing: bool = False,
    stored: AdminMaintenanceWindowRecord = EMPTY,
) -> tuple[UpdateMaintenanceUseCase, _Log, _Maintenance, _AuditService, list[int]]:
    log = _Log()
    maintenance = _Maintenance(log, stored=stored, missing=missing)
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

    use_case = UpdateMaintenanceUseCase(
        maintenance,
        audit,
        None,  # type: ignore[arg-type]
        _UnitOfWork(log),
        clock=clock,
    )
    return use_case, log, maintenance, service, clock_reads


def _command(
    starts_at: datetime | None = NOW + timedelta(hours=2),
    ends_at: datetime | None = NOW + timedelta(hours=4),
) -> UpdateMaintenanceWindowCommand:
    return UpdateMaintenanceWindowCommand(starts_at=starts_at, ends_at=ends_at, reason=REASON)


def test_setting_a_window_locks_writes_utc_audits_last_and_commits_with_one_clock_read() -> None:
    use_case, log, maintenance, service, clock_reads = _use_case()
    starts_at = (NOW + timedelta(hours=2)).astimezone(ALMATY)
    ends_at = (NOW + timedelta(hours=4)).astimezone(ALMATY)

    result = asyncio.run(use_case.execute(STAFF, _command(starts_at, ends_at)))

    assert log.steps == ["lock", "write", "audit", "commit"]
    assert len(clock_reads) == 1
    assert maintenance.written == {
        "starts_at": NOW + timedelta(hours=2),
        "ends_at": NOW + timedelta(hours=4),
        "staff_id": STAFF.user_id,
        "now": NOW,
    }
    assert maintenance.written["starts_at"].utcoffset() == timedelta(0)
    assert result.updated_at == NOW
    [entry] = service.entries
    assert entry.action == "app_configs.maintenance_window.updated"
    assert entry.module == "app_configs"
    assert entry.object_type == "maintenance_window"
    assert entry.object_id is None
    assert entry.reason == REASON
    assert entry.actor.actor_id == STAFF.user_id
    assert entry.details == {
        "before": {"starts_at": None, "ends_at": None},
        "after": {
            "starts_at": "2026-12-05T11:00:00+00:00",
            "ends_at": "2026-12-05T13:00:00+00:00",
        },
    }


def test_clearing_a_window_writes_nulls_and_audits_the_previous_window() -> None:
    stored = AdminMaintenanceWindowRecord(
        starts_at=NOW + timedelta(hours=2), ends_at=NOW + timedelta(hours=4), updated_at=EARLIER
    )
    use_case, log, maintenance, service, _ = _use_case(stored=stored)

    result = asyncio.run(use_case.execute(STAFF, _command(None, None)))

    assert log.steps == ["lock", "write", "audit", "commit"]
    assert maintenance.written is not None
    assert (maintenance.written["starts_at"], maintenance.written["ends_at"]) == (None, None)
    assert (result.starts_at, result.ends_at) == (None, None)
    [entry] = service.entries
    assert entry.details == {
        "before": {
            "starts_at": "2026-12-05T11:00:00+00:00",
            "ends_at": "2026-12-05T13:00:00+00:00",
        },
        "after": {"starts_at": None, "ends_at": None},
    }


def test_a_running_window_with_a_past_start_is_saved() -> None:
    use_case, log, *_ = _use_case()

    asyncio.run(
        use_case.execute(STAFF, _command(NOW - timedelta(hours=1), NOW + timedelta(hours=1)))
    )

    assert log.steps == ["lock", "write", "audit", "commit"]


@pytest.mark.parametrize(
    "command",
    [
        _command(None, NOW + timedelta(hours=4)),
        _command(NOW + timedelta(hours=2), None),
        _command(NOW + timedelta(hours=4), NOW + timedelta(hours=2)),
        _command(NOW - timedelta(hours=2), NOW),
        _command(NOW + timedelta(hours=1), NOW + timedelta(days=7, hours=2)),
    ],
)
def test_an_invalid_window_writes_nothing_and_rolls_back(
    command: UpdateMaintenanceWindowCommand,
) -> None:
    use_case, log, maintenance, service, _ = _use_case()

    with pytest.raises(MaintenanceWindowInvalidError):
        asyncio.run(use_case.execute(STAFF, command))

    assert log.steps == ["rollback"]
    assert maintenance.written is None
    assert service.entries == []


def test_a_failing_audit_insert_rolls_the_write_back() -> None:
    use_case, log, *_ = _use_case(audit_fails=True)

    with pytest.raises(RuntimeError):
        asyncio.run(use_case.execute(STAFF, _command()))

    assert log.steps == ["lock", "write", "audit", "rollback"]


def test_a_missing_row_is_a_defect_and_rolls_back() -> None:
    use_case, log, *_ = _use_case(missing=True)

    with pytest.raises(LookupError):
        asyncio.run(use_case.execute(STAFF, _command()))

    assert log.steps == ["lock", "rollback"]


def test_the_get_returns_the_stored_row_without_writing() -> None:
    log = _Log()

    result = asyncio.run(GetMaintenanceUseCase(_Maintenance(log)).execute())

    assert result == EMPTY
    assert log.steps == ["get"]


def test_the_get_of_a_missing_row_raises_lookup_error() -> None:
    log = _Log()

    with pytest.raises(LookupError):
        asyncio.run(GetMaintenanceUseCase(_Maintenance(log, missing=True)).execute())

    assert log.steps == ["get"]


def test_a_failing_rollback_is_logged_and_the_original_error_is_raised(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def failing_rollback(self: _UnitOfWork) -> None:
        self.log.steps.append("rollback")
        raise ConnectionError("synthetic rollback failure")

    monkeypatch.setattr(_UnitOfWork, "rollback", failing_rollback)
    use_case, log, *_ = _use_case(audit_fails=True)

    with pytest.raises(RuntimeError, match="audit insert failed"):
        asyncio.run(use_case.execute(STAFF, _command()))

    assert log.steps[-1] == "rollback"
    assert "app_configs_maintenance_window_rollback_failed" in caplog.text
