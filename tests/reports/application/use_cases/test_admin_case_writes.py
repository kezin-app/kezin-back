"""Triage and assignment of a case (story 10-16; BRQ-13 S1 step 4, R1, 4.7)."""

import asyncio
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.accounts import AccountSummary
from app.common.contracts.staff_credentials import StaffAccountState
from app.modules.reports.application.use_cases import assign_admin_case, triage_admin_case
from app.modules.reports.application.use_cases.assign_admin_case import AssignAdminCaseUseCase
from app.modules.reports.application.use_cases.triage_admin_case import TriageAdminCaseUseCase
from app.modules.reports.domain.entities import AdminCaseState
from app.modules.reports.domain.enums import CaseKind, CaseStatus, Severity, TargetType
from app.modules.reports.domain.exceptions import (
    AdminReportAssigneeInvalidError,
    AdminReportCaseClosedError,
    ReportCaseNotFoundError,
)

STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.MODERATOR, 1)
NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
CREATED = NOW - timedelta(days=2)
DETAIL = object()


def _state(**overrides: Any) -> AdminCaseState:
    values: dict[str, Any] = {
        "id": uuid4(),
        "case_number": "KZ-2026-000001",
        "kind": CaseKind.REPORT,
        "status": CaseStatus.RECEIVED,
        "severity": Severity.S3,
        "group_id": None,
        "created_at": CREATED,
        "due_at": CREATED + timedelta(days=20),
        "appeal_until": None,
        "reply_text": None,
        "target_type": TargetType.USER,
        "target_id": uuid4(),
        "target_owner_user_id": None,
        "review_round": None,
    }
    values.update(overrides)
    return AdminCaseState(**values)


class _Cases:
    def __init__(self, log: list[str], state: AdminCaseState | None) -> None:
        self.log = log
        self.state = state
        self.triage: dict[str, Any] | None = None
        self.assigned: tuple[Sequence[UUID], UUID | None] | None = None
        self.members: list[UUID] = []

    async def lock_case(self, case_id: UUID) -> AdminCaseState | None:
        self.log.append("lock")
        return self.state

    async def apply_triage(self, case_id: UUID, **values: Any) -> None:
        self.log.append("triage")
        self.triage = values

    async def open_member_case_ids(self, group_id: UUID) -> Sequence[UUID]:
        return self.members

    async def set_assignee(self, case_ids: Sequence[UUID], assignee: UUID | None) -> None:
        self.log.append("assign")
        self.assigned = (case_ids, assignee)


class _Accounts:
    def __init__(self, summaries: Mapping[UUID, AccountSummary]) -> None:
        self.summaries = summaries

    async def get_account_summary(self, user_id: UUID) -> AccountSummary | None:
        return self.summaries.get(user_id)


class _StaffStates:
    def __init__(self, states: Mapping[UUID, StaffAccountState]) -> None:
        self.states = states

    async def get_staff_accounts(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, StaffAccountState]:
        return {i: self.states[i] for i in user_ids if i in self.states}


class _AuditService:
    def __init__(self, log: list[str]) -> None:
        self.log = log
        self.entries: list[Any] = []

    async def record_action(self, session: Any, entry: Any) -> UUID:
        self.log.append("audit")
        self.entries.append(entry)
        return uuid4()


class _Credentials:
    async def get_staff_accounts(self, ids: Collection[UUID]) -> Mapping[UUID, StaffAccountState]:
        return {STAFF.user_id: StaffAccountState("s@example.test", "active", False, None)}


class _UnitOfWork:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def commit(self) -> None:
        self.log.append("commit")

    async def rollback(self) -> None:
        self.log.append("rollback")


@pytest.fixture(autouse=True)
def _no_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    async def detail(*args: Any, **kwargs: Any) -> object:
        return DETAIL

    monkeypatch.setattr(triage_admin_case, "build_admin_case_detail", detail)
    monkeypatch.setattr(assign_admin_case, "build_admin_case_detail", detail)


def _audit(log: list[str]) -> tuple[AdminAuditContext, _AuditService]:
    service = _AuditService(log)
    context = AdminAuditContext(
        service=service,  # type: ignore[arg-type]
        session_maker=None,  # type: ignore[arg-type]
        credentials=_Credentials(),  # type: ignore[arg-type]
    )
    return context, service


def _triage(cases: _Cases, log: list[str]) -> tuple[TriageAdminCaseUseCase, _AuditService]:
    audit, service = _audit(log)
    use_case = TriageAdminCaseUseCase(
        cases,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        audit,
        None,  # type: ignore[arg-type]
        _UnitOfWork(log),
        clock=lambda: NOW,
    )
    return use_case, service


def _assign(
    cases: _Cases,
    log: list[str],
    accounts: _Accounts,
    credentials: Any = None,
) -> tuple[AssignAdminCaseUseCase, _AuditService]:
    audit, service = _audit(log)
    use_case = AssignAdminCaseUseCase(
        cases,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        accounts,  # type: ignore[arg-type]
        credentials or _StaffStates({}),
        None,  # type: ignore[arg-type]
        audit,
        None,  # type: ignore[arg-type]
        _UnitOfWork(log),
        clock=lambda: NOW,
    )
    return use_case, service


def _summary(user_id: UUID, role: Any, status: Any = "active") -> AccountSummary:
    return AccountSummary(user_id, role, status, None, None, None, None, 1)


def test_triage_moves_a_received_case_and_recomputes_the_target_deadline() -> None:
    log: list[str] = []
    state = _state()
    cases = _Cases(log, state)
    use_case, audit = _triage(cases, log)

    result = asyncio.run(use_case.execute(STAFF, state.id, Severity.S1, "urgent"))

    assert result is DETAIL
    assert log == ["lock", "triage", "audit", "commit"]
    assert cases.triage is not None
    assert cases.triage["moves_to_triaged"] is True
    assert cases.triage["target_due_at"] == CREATED + timedelta(days=5)
    assert audit.entries[0].details == {"severity": "s1", "previous_severity": "s3"}
    assert audit.entries[0].reason == "urgent"


def test_triage_of_a_decided_case_keeps_its_status() -> None:
    log: list[str] = []
    cases = _Cases(log, _state(status=CaseStatus.DECIDED))
    use_case, _ = _triage(cases, log)

    asyncio.run(use_case.execute(STAFF, uuid4(), Severity.S4, None))

    assert cases.triage is not None
    assert cases.triage["moves_to_triaged"] is False
    assert cases.triage["target_due_at"] == CREATED + timedelta(days=10)


def test_triage_of_an_appeal_keeps_its_target_deadline() -> None:
    log: list[str] = []
    cases = _Cases(log, _state(kind=CaseKind.APPEAL))
    use_case, _ = _triage(cases, log)

    asyncio.run(use_case.execute(STAFF, uuid4(), Severity.S2, None))

    assert cases.triage is not None
    assert cases.triage["target_due_at"] is None


@pytest.mark.parametrize(
    ("state", "error"),
    [
        (None, ReportCaseNotFoundError),
        (_state(status=CaseStatus.CLOSED), AdminReportCaseClosedError),
    ],
)
def test_triage_refuses_a_missing_or_closed_case(
    state: AdminCaseState | None, error: type[Exception]
) -> None:
    log: list[str] = []
    use_case, _ = _triage(_Cases(log, state), log)

    with pytest.raises(error):
        asyncio.run(use_case.execute(STAFF, uuid4(), Severity.S2, None))

    assert log == ["lock", "rollback"]


def test_assign_a_grouped_case_assigns_every_open_member() -> None:
    log: list[str] = []
    assignee = uuid4()
    state = _state(group_id=uuid4())
    cases = _Cases(log, state)
    cases.members = [state.id, uuid4()]
    use_case, audit = _assign(cases, log, _Accounts({assignee: _summary(assignee, "admin")}))

    asyncio.run(use_case.execute(STAFF, state.id, assignee))

    assert cases.assigned == (cases.members, assignee)
    assert log == ["lock", "assign", "audit", "commit"]
    assert audit.entries[0].details["case_count"] == 2


def test_unassign_a_single_case_skips_the_assignee_check() -> None:
    log: list[str] = []
    state = _state()
    cases = _Cases(log, state)
    use_case, _ = _assign(cases, log, _Accounts({}))

    asyncio.run(use_case.execute(STAFF, state.id, None))

    assert cases.assigned == ([state.id], None)


@pytest.mark.parametrize(
    ("role", "status"),
    [("support", "active"), ("user", "active"), ("moderator", "suspended")],
)
def test_assign_refuses_a_staff_member_who_cannot_moderate(role: Any, status: Any) -> None:
    log: list[str] = []
    assignee = uuid4()
    cases = _Cases(log, _state())
    use_case, _ = _assign(cases, log, _Accounts({assignee: _summary(assignee, role, status)}))

    with pytest.raises(AdminReportAssigneeInvalidError):
        asyncio.run(use_case.execute(STAFF, uuid4(), assignee))

    assert cases.assigned is None
    assert log == ["lock", "rollback"]


def test_assign_refuses_a_disabled_staff_account() -> None:
    log: list[str] = []
    assignee = uuid4()
    cases = _Cases(log, _state())
    states = _StaffStates({assignee: StaffAccountState("a@example.test", "disabled", False, None)})
    use_case, _ = _assign(
        cases, log, _Accounts({assignee: _summary(assignee, "moderator")}), states
    )

    with pytest.raises(AdminReportAssigneeInvalidError):
        asyncio.run(use_case.execute(STAFF, uuid4(), assignee))

    assert cases.assigned is None


def test_assign_refuses_a_closed_case() -> None:
    log: list[str] = []
    use_case, _ = _assign(_Cases(log, _state(status=CaseStatus.CLOSED)), log, _Accounts({}))

    with pytest.raises(AdminReportCaseClosedError):
        asyncio.run(use_case.execute(STAFF, uuid4(), None))
