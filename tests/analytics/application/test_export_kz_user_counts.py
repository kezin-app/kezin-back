import asyncio
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.audit import AuditAccessInput
from app.common.contracts.staff_credentials import StaffAccountState
from app.modules.analytics.application.use_cases.export_kz_user_counts import (
    ExportKzUserCountsUseCase,
)
from app.modules.analytics.domain.exceptions import AnalyticsRangeInvalidError
from tests.analytics.kz_count_fakes import InMemoryKzCounts, stored

STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.ADMIN, 1)
FIRST = date(2026, 11, 1)
LAST = date(2026, 11, 30)


class _AuditService:
    def __init__(self, steps: list[str]) -> None:
        self.steps = steps
        self.entries: list[AuditAccessInput] = []

    async def record_action(self, session: Any, entry: Any) -> UUID:
        raise NotImplementedError

    async def record_access(self, session: Any, entry: AuditAccessInput) -> UUID:
        self.steps.append("access")
        self.entries.append(entry)
        return uuid4()


class _Credentials:
    async def get_staff_accounts(self, ids: Sequence[UUID]) -> Mapping[UUID, StaffAccountState]:
        return {STAFF.user_id: StaffAccountState("s@example.test", "active", False, None)}


class _UnitOfWork:
    def __init__(self, steps: list[str], *, failing_commit: bool = False) -> None:
        self.steps = steps
        self.failing_commit = failing_commit

    async def commit(self) -> None:
        self.steps.append("commit")
        if self.failing_commit:
            raise RuntimeError("commit failed")

    async def rollback(self) -> None:
        self.steps.append("rollback")


def _use_case(
    counts: InMemoryKzCounts, *, failing_commit: bool = False
) -> tuple[ExportKzUserCountsUseCase, _AuditService]:
    service = _AuditService(counts.steps)
    audit = AdminAuditContext(
        service=service,  # type: ignore[arg-type]
        session_maker=None,  # type: ignore[arg-type]
        credentials=_Credentials(),  # type: ignore[arg-type]
    )
    use_case = ExportKzUserCountsUseCase(
        counts,
        audit,
        None,  # type: ignore[arg-type]
        _UnitOfWork(counts.steps, failing_commit=failing_commit),
    )
    return use_case, service


def test_the_export_records_the_access_reads_and_commits_once() -> None:
    counts = InMemoryKzCounts([stored(FIRST, 7, guest_estimate=2), stored(LAST, 9)])
    use_case, service = _use_case(counts)

    csv_text = asyncio.run(use_case.execute(STAFF, FIRST, LAST))

    assert csv_text == "date,count\n2026-11-01,7\n2026-11-30,9\n"
    assert counts.steps == ["access", "read", "commit"]
    (entry,) = service.entries
    assert entry.access_kind == "csv_export"
    assert entry.object_type == "analytics_kz_user_counts"
    assert entry.object_id is None
    assert dict(entry.details) == {"from": "2026-11-01", "to": "2026-11-30"}
    assert entry.actor.actor_id == STAFF.user_id


def test_a_failing_read_rolls_the_access_entry_back() -> None:
    counts = InMemoryKzCounts(failing_read=True)
    use_case, _ = _use_case(counts)

    with pytest.raises(RuntimeError, match="database gone"):
        asyncio.run(use_case.execute(STAFF, FIRST, LAST))

    assert counts.steps == ["access", "read", "rollback"]


def test_a_failing_commit_rolls_back() -> None:
    counts = InMemoryKzCounts()
    use_case, _ = _use_case(counts, failing_commit=True)

    with pytest.raises(RuntimeError, match="commit failed"):
        asyncio.run(use_case.execute(STAFF, FIRST, LAST))

    assert counts.steps == ["access", "read", "commit", "rollback"]


def test_an_invalid_range_writes_nothing() -> None:
    counts = InMemoryKzCounts()
    use_case, service = _use_case(counts)

    with pytest.raises(AnalyticsRangeInvalidError):
        asyncio.run(use_case.execute(STAFF, LAST, FIRST))

    assert counts.steps == []
    assert service.entries == []
