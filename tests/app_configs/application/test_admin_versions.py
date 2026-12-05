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
from app.modules.app_configs.application.dto import UpdateAppVersionCommand
from app.modules.app_configs.application.use_cases.list_versions import ListVersionsUseCase
from app.modules.app_configs.application.use_cases.update_version import UpdateVersionUseCase
from app.modules.app_configs.domain.entities import AdminAppVersionRecord
from app.modules.app_configs.domain.exceptions import VersionOrderInvalidError

STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.ADMIN, 1)
EARLIER = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
STORE = "https://apps.apple.com/app/id1"


class _Log:
    def __init__(self) -> None:
        self.steps: list[str] = []


class _Versions:
    def __init__(self, log: _Log, rows: dict[str, AdminAppVersionRecord]) -> None:
        self.log = log
        self.rows = rows
        self.written: dict[str, Any] | None = None
        self.listed: dict[str, Any] | None = None

    async def list_page(
        self, *, sort_key: str, sorting_method: SortingMethod, offset: int, limit: int
    ) -> tuple[list[AdminAppVersionRecord], int]:
        self.listed = {
            "sort_key": sort_key,
            "sorting_method": sorting_method,
            "offset": offset,
            "limit": limit,
        }
        rows = sorted(self.rows.values(), key=lambda row: row.platform)
        return rows[offset : offset + limit], len(rows)

    async def lock_version(self, platform: str) -> AdminAppVersionRecord:
        self.log.steps.append("lock")
        if platform not in self.rows:
            raise LookupError(f"app_versions has no row for {platform!r}")
        return self.rows[platform]

    async def update_version(
        self,
        platform: str,
        *,
        latest_version: str,
        minimum_version: str,
        store_url: str | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminAppVersionRecord:
        self.log.steps.append("write")
        self.written = {"platform": platform, "staff_id": staff_id, "now": now}
        return AdminAppVersionRecord(platform, latest_version, minimum_version, store_url, now)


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


def _row(platform: str = "ios") -> AdminAppVersionRecord:
    return AdminAppVersionRecord(platform, "1.0.0", "1.0.0", "https://old.example.test", EARLIER)


def _use_case(
    *, audit_fails: bool = False, rows: dict[str, AdminAppVersionRecord] | None = None
) -> tuple[UpdateVersionUseCase, _Log, _Versions, _AuditService, list[int]]:
    log = _Log()
    versions = _Versions(log, {"ios": _row()} if rows is None else rows)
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

    use_case = UpdateVersionUseCase(
        versions,
        audit,
        None,  # type: ignore[arg-type]
        _UnitOfWork(log),
        clock=clock,
    )
    return use_case, log, versions, service, clock_reads


def _command(latest: str = "1.2.0", minimum: str = "1.1.0") -> UpdateAppVersionCommand:
    return UpdateAppVersionCommand(latest_version=latest, minimum_version=minimum, store_url=STORE)


def test_an_update_locks_writes_audits_last_and_commits_with_one_clock_read() -> None:
    use_case, log, versions, service, clock_reads = _use_case()

    result = asyncio.run(use_case.execute(STAFF, "ios", _command()))

    assert log.steps == ["lock", "write", "audit", "commit"]
    assert len(clock_reads) == 1
    assert versions.written == {"platform": "ios", "staff_id": STAFF.user_id, "now": NOW}
    assert result == AdminAppVersionRecord("ios", "1.2.0", "1.1.0", STORE, NOW)
    [entry] = service.entries
    assert entry.action == "app_configs.version.updated"
    assert entry.module == "app_configs"
    assert entry.object_type == "app_version"
    assert entry.object_id is None
    assert entry.reason is None
    assert entry.actor.actor_id == STAFF.user_id
    assert entry.details == {
        "platform": "ios",
        "before": {
            "latest_version": "1.0.0",
            "minimum_version": "1.0.0",
            "store_url": "https://old.example.test",
        },
        "after": {"latest_version": "1.2.0", "minimum_version": "1.1.0", "store_url": STORE},
    }


def test_equal_versions_are_saved() -> None:
    use_case, log, *_ = _use_case()

    result = asyncio.run(use_case.execute(STAFF, "ios", _command("1.2.0", "1.2.0")))

    assert result.minimum_version == result.latest_version == "1.2.0"
    assert log.steps[-1] == "commit"


def test_an_unchanged_body_is_still_written_and_audited() -> None:
    use_case, log, *_ = _use_case()

    asyncio.run(use_case.execute(STAFF, "ios", _command("1.0.0", "1.0.0")))

    assert log.steps == ["lock", "write", "audit", "commit"]


def test_a_minimum_above_the_latest_writes_nothing_and_rolls_back() -> None:
    use_case, log, versions, service, _ = _use_case()

    with pytest.raises(VersionOrderInvalidError):
        asyncio.run(use_case.execute(STAFF, "ios", _command("1.9.0", "1.10.0")))

    assert log.steps == ["rollback"]
    assert versions.written is None
    assert service.entries == []


def test_a_failing_audit_insert_rolls_the_write_back() -> None:
    use_case, log, *_ = _use_case(audit_fails=True)

    with pytest.raises(RuntimeError):
        asyncio.run(use_case.execute(STAFF, "ios", _command()))

    assert log.steps == ["lock", "write", "audit", "rollback"]


def test_a_missing_platform_row_is_a_defect_and_rolls_back() -> None:
    use_case, log, *_ = _use_case(rows={})

    with pytest.raises(LookupError):
        asyncio.run(use_case.execute(STAFF, "ios", _command()))

    assert log.steps == ["lock", "rollback"]


def test_the_list_pages_the_rows_with_the_requested_order() -> None:
    log = _Log()
    versions = _Versions(log, {platform: _row(platform) for platform in ("web", "ios", "android")})
    request = PaginationParams(
        page_number=1, limit=2, sorting_method=SortingMethod.ASC, sort_key="platform"
    )

    page = asyncio.run(ListVersionsUseCase(versions).execute(request))

    assert [item.platform for item in page.items] == ["android", "ios"]
    assert versions.listed == {
        "sort_key": "platform",
        "sorting_method": SortingMethod.ASC,
        "offset": 0,
        "limit": 2,
    }
    assert page.pagination.total_items == 3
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
        asyncio.run(use_case.execute(STAFF, "ios", _command()))

    assert log.steps[-1] == "rollback"
    assert "app_configs_version_rollback_failed" in caplog.text
