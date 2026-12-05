import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.staff_credentials import StaffAccountState
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.app_configs.application.dto import UpdateAppParameterCommand
from app.modules.app_configs.application.use_cases.list_parameters import ListParametersUseCase
from app.modules.app_configs.application.use_cases.update_parameter import UpdateParameterUseCase
from app.modules.app_configs.domain.entities import AdminAppParameterRecord
from app.modules.app_configs.domain.exceptions import (
    AppConfigKeyUnknownError,
    ValueTypeMismatchError,
)

STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.ADMIN, 1)
EARLIER = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
FLAG = "events.pilot_pre_review_enabled"
COUNT = "events.synthetic_count"
REASON = "Pilot review is over"


class _Log:
    def __init__(self) -> None:
        self.steps: list[str] = []


class _Parameters:
    def __init__(self, log: _Log, rows: dict[str, AdminAppParameterRecord]) -> None:
        self.log = log
        self.rows = rows
        self.written: dict[str, Any] | None = None
        self.listed: dict[str, Any] | None = None

    async def list_page(
        self, *, sort_key: str, sorting_method: SortingMethod, offset: int, limit: int
    ) -> tuple[list[AdminAppParameterRecord], int]:
        self.listed = {
            "sort_key": sort_key,
            "sorting_method": sorting_method,
            "offset": offset,
            "limit": limit,
        }
        rows = sorted(self.rows.values(), key=lambda row: row.key)
        return rows[offset : offset + limit], len(rows)

    async def lock(self, key: str) -> AdminAppParameterRecord | None:
        self.log.steps.append("lock")
        return self.rows.get(key)

    async def update(
        self,
        key: str,
        *,
        bool_value: bool | None,
        int_value: int | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminAppParameterRecord:
        self.log.steps.append("write")
        self.written = {
            "key": key,
            "bool_value": bool_value,
            "int_value": int_value,
            "staff_id": staff_id,
            "now": now,
        }
        stored = self.rows[key]
        return AdminAppParameterRecord(
            key, stored.value_type, bool_value, int_value, stored.description, now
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


def _rows() -> dict[str, AdminAppParameterRecord]:
    return {
        FLAG: AdminAppParameterRecord(FLAG, "bool", True, None, "Pilot review", EARLIER),
        COUNT: AdminAppParameterRecord(COUNT, "int", None, 3, "Synthetic count", EARLIER),
    }


def _use_case(
    *, audit_fails: bool = False
) -> tuple[UpdateParameterUseCase, _Log, _Parameters, _AuditService, list[int]]:
    log = _Log()
    parameters = _Parameters(log, _rows())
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

    use_case = UpdateParameterUseCase(
        parameters,
        audit,
        None,  # type: ignore[arg-type]
        _UnitOfWork(log),
        clock=clock,
    )
    return use_case, log, parameters, service, clock_reads


def _command(
    bool_value: bool | None = False, int_value: int | None = None
) -> UpdateAppParameterCommand:
    return UpdateAppParameterCommand(bool_value=bool_value, int_value=int_value, reason=REASON)


def test_a_bool_update_locks_writes_audits_last_and_commits_with_one_clock_read() -> None:
    use_case, log, parameters, service, clock_reads = _use_case()

    result = asyncio.run(use_case.execute(STAFF, FLAG, _command(False)))

    assert log.steps == ["lock", "write", "audit", "commit"]
    assert len(clock_reads) == 1
    assert parameters.written == {
        "key": FLAG,
        "bool_value": False,
        "int_value": None,
        "staff_id": STAFF.user_id,
        "now": NOW,
    }
    assert result == AdminAppParameterRecord(FLAG, "bool", False, None, "Pilot review", NOW)
    [entry] = service.entries
    assert entry.action == "app_configs.parameter.updated"
    assert entry.module == "app_configs"
    assert entry.object_type == "app_parameter"
    assert entry.object_id is None
    assert entry.reason == REASON
    assert entry.actor.actor_id == STAFF.user_id
    assert entry.details == {
        "key": FLAG,
        "value_type": "bool",
        "before": {"bool_value": True, "int_value": None},
        "after": {"bool_value": False, "int_value": None},
    }


def test_an_int_update_is_saved() -> None:
    use_case, log, _, service, _ = _use_case()

    result = asyncio.run(use_case.execute(STAFF, COUNT, _command(None, 7)))

    assert (result.bool_value, result.int_value) == (None, 7)
    assert log.steps[-1] == "commit"
    assert service.entries[0].details["after"] == {"bool_value": None, "int_value": 7}


def test_an_unchanged_value_is_still_written_and_audited() -> None:
    use_case, log, *_ = _use_case()

    asyncio.run(use_case.execute(STAFF, FLAG, _command(True)))

    assert log.steps == ["lock", "write", "audit", "commit"]


def test_an_unknown_key_writes_nothing_and_rolls_back() -> None:
    use_case, log, parameters, service, _ = _use_case()

    with pytest.raises(AppConfigKeyUnknownError):
        asyncio.run(use_case.execute(STAFF, "events.no_such_key", _command()))

    assert log.steps == ["lock", "rollback"]
    assert parameters.written is None
    assert service.entries == []


@pytest.mark.parametrize(
    ("key", "bool_value", "int_value"),
    [(FLAG, None, 1), (FLAG, None, None), (FLAG, True, 1), (COUNT, True, None)],
)
def test_a_value_of_the_wrong_type_writes_nothing_and_rolls_back(
    key: str, bool_value: bool | None, int_value: int | None
) -> None:
    use_case, log, parameters, service, _ = _use_case()

    with pytest.raises(ValueTypeMismatchError):
        asyncio.run(use_case.execute(STAFF, key, _command(bool_value, int_value)))

    assert log.steps == ["lock", "rollback"]
    assert parameters.written is None
    assert service.entries == []


def test_a_failing_audit_insert_rolls_the_write_back() -> None:
    use_case, log, *_ = _use_case(audit_fails=True)

    with pytest.raises(RuntimeError):
        asyncio.run(use_case.execute(STAFF, FLAG, _command()))

    assert log.steps == ["lock", "write", "audit", "rollback"]


def test_the_list_passes_the_paging_arguments_through() -> None:
    log = _Log()
    parameters = _Parameters(log, _rows())
    request = PaginationParams(
        page_number=1, limit=1, sorting_method=SortingMethod.ASC, sort_key="key"
    )

    page = asyncio.run(ListParametersUseCase(parameters).execute(request))

    assert [item.key for item in page.items] == [FLAG]
    assert parameters.listed == {
        "sort_key": "key",
        "sorting_method": SortingMethod.ASC,
        "offset": 0,
        "limit": 1,
    }
    assert page.pagination.total_items == 2
    assert page.pagination.has_next is True
    assert log.steps == []


def test_a_failing_rollback_is_logged_and_the_original_error_is_raised(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def failing_rollback(self: _UnitOfWork) -> None:
        self.log.steps.append("rollback")
        raise ConnectionError("synthetic rollback failure")

    monkeypatch.setattr(_UnitOfWork, "rollback", failing_rollback)
    use_case, log, *_ = _use_case(audit_fails=True)

    with pytest.raises(RuntimeError, match="audit insert failed"):
        asyncio.run(use_case.execute(STAFF, FLAG, _command()))

    assert log.steps[-1] == "rollback"
    assert "app_configs_parameter_rollback_failed" in caplog.text
