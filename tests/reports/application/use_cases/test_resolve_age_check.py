"""Resolving the suspected-minor age check (story 10-19; BRQ-13 A7; BRQ-01 A15)."""

import asyncio
from collections.abc import Collection, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.staff_credentials import StaffAccountState
from app.modules.reports.application.dto import ResolveAgeCheckCommand
from app.modules.reports.application.use_cases import resolve_age_check
from app.modules.reports.application.use_cases.resolve_age_check import ResolveAgeCheckUseCase
from app.modules.reports.domain.entities import AdminActionRecord
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    AgeCheckOutcome,
    LiftReason,
    TargetType,
)
from app.modules.reports.domain.events import (
    AGE_CHECK_CONFIRMED,
    MODERATION_ACTION_REVERTED,
)
from app.modules.reports.domain.exceptions import (
    AdminReportAgeCheckNotPendingError,
    AdminReportRuleRequiredError,
    ReportDecisionNotFoundError,
)
from tests.reports.application.fakes import FakeActions, FakeOutbox, record_of

STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.MODERATOR, 1)
NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
DTO = object()


class _AgeChecks:
    def __init__(self, log: list[str]) -> None:
        self.log = log
        self.decided: list[tuple[UUID, AgeCheckOutcome, UUID]] = []

    async def decide_age_check(
        self, action_id: UUID, outcome: AgeCheckOutcome, staff_id: UUID, at: datetime
    ) -> None:
        self.log.append("decide")
        self.decided.append((action_id, outcome, staff_id))


class _AdminActions:
    def __init__(self, record: AdminActionRecord | None) -> None:
        self.record = record

    async def get(self, action_id: UUID) -> AdminActionRecord | None:
        return self.record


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
def _no_dtos(monkeypatch: pytest.MonkeyPatch) -> None:
    async def dtos(*args: Any, **kwargs: Any) -> tuple[object]:
        return (DTO,)

    monkeypatch.setattr(resolve_age_check, "load_admin_action_dtos", dtos)


def _suspension(case_id: UUID) -> Any:
    from app.modules.reports.domain.entities import NewModerationAction

    subject = uuid4()
    return NewModerationAction(
        id=uuid4(),
        case_id=case_id,
        group_id=None,
        actor_kind=ActorKind.STAFF,
        actor_staff_id=uuid4(),
        action_type=ActionType.SUSPEND,
        restriction_kind=None,
        target_type=TargetType.USER,
        target_id=subject,
        subject_user_id=subject,
        rule_code="P1",
        reason="The profile says the person is 16.",
        severity=None,
        is_interim=False,
        is_suspected_minor=True,
        expected_target_state=None,
        review_round=None,
        restore_reason=None,
        age_check_due_at=NOW + timedelta(days=5),
        starts_at=NOW - timedelta(days=2),
        ends_at=None,
        appeal_until=NOW + timedelta(days=12),
        reverts_action_id=None,
        automated_decision_id=None,
        evidence_ref=None,
        authority_order_ref=None,
        police_report_ref=None,
        created_at=NOW - timedelta(days=2),
        applied_emitted_at=NOW - timedelta(days=2),
    )


def _admin_record(action: Any) -> AdminActionRecord:
    return AdminActionRecord(
        id=action.id,
        case_id=action.case_id,
        group_id=None,
        actor_kind=ActorKind.STAFF,
        actor_staff_id=action.actor_staff_id,
        action_type=ActionType.SUSPEND,
        restriction_kind=None,
        target_type=TargetType.USER,
        target_id=action.target_id,
        subject_user_id=action.subject_user_id,
        rule_code="P1",
        reason=action.reason,
        severity=None,
        is_interim=False,
        is_suspected_minor=True,
        age_check_due_at=action.age_check_due_at,
        age_check_outcome=None,
        starts_at=action.starts_at,
        ends_at=None,
        appeal_until=action.appeal_until,
        reverts_action_id=None,
        reverted_by_action_id=None,
        automated_decision_id=None,
        evidence_ref=None,
        authority_order_ref=None,
        expected_target_state=None,
        review_round=None,
        restore_reason=None,
        rejected_at=None,
        rejection_reason=None,
        created_at=action.created_at,
    )


def _setup(
    log: list[str],
) -> tuple[ResolveAgeCheckUseCase, FakeActions, _AgeChecks, FakeOutbox, _AuditService, Any]:
    case_id = uuid4()
    suspension = _suspension(case_id)
    actions = FakeActions(cases={case_id})
    actions.rows[suspension.id] = record_of(suspension)
    age_checks = _AgeChecks(log)
    outbox = FakeOutbox()
    service = _AuditService(log)
    audit = AdminAuditContext(
        service=service,  # type: ignore[arg-type]
        session_maker=None,  # type: ignore[arg-type]
        credentials=_Credentials(),  # type: ignore[arg-type]
    )
    use_case = ResolveAgeCheckUseCase(
        actions,  # type: ignore[arg-type]
        age_checks,
        _AdminActions(_admin_record(suspension)),  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        outbox,
        audit,
        None,  # type: ignore[arg-type]
        _UnitOfWork(log),
        clock=lambda: NOW,
    )
    return use_case, actions, age_checks, outbox, service, suspension


def _command(outcome: AgeCheckOutcome, reason: str = "A passport copy shows 19.") -> Any:
    return ResolveAgeCheckCommand(
        outcome=outcome, rule_code="P1", reason=reason, evidence_ref="doc-2026-12-05"
    )


def test_refuted_restores_the_suspension_and_records_the_outcome() -> None:
    log: list[str] = []
    use_case, actions, age_checks, outbox, audit, suspension = _setup(log)

    result = asyncio.run(use_case.execute(STAFF, suspension.id, _command(AgeCheckOutcome.REFUTED)))

    assert result is DTO
    (restore,) = actions.added
    assert restore.action_type is ActionType.RESTORE
    assert restore.reverts_action_id == suspension.id
    assert restore.restore_reason is LiftReason.MODERATOR_LIFTED
    assert restore.case_id == suspension.case_id
    assert outbox.names() == [MODERATION_ACTION_REVERTED]
    assert age_checks.decided == [(suspension.id, AgeCheckOutcome.REFUTED, STAFF.user_id)]
    assert log == ["decide", "audit", "commit"]
    entry = audit.entries[0]
    assert entry.action == "reports.age_check.resolve"
    assert entry.details["restore_action_id"] == str(restore.id)
    assert entry.evidence_ref == "doc-2026-12-05"


def test_confirmed_minor_keeps_the_suspension_and_emits_the_confirmation() -> None:
    log: list[str] = []
    use_case, actions, age_checks, outbox, _, suspension = _setup(log)

    asyncio.run(use_case.execute(STAFF, suspension.id, _command(AgeCheckOutcome.CONFIRMED_MINOR)))

    assert actions.added == []
    assert outbox.names() == [AGE_CHECK_CONFIRMED]
    assert outbox.events[0].payload["user_id"] == suspension.subject_user_id
    assert outbox.events[0].payload["confirmed_at"] == NOW
    assert age_checks.decided[0][1] is AgeCheckOutcome.CONFIRMED_MINOR


def test_a_closed_check_is_refused_and_rolled_back() -> None:
    log: list[str] = []
    use_case, actions, _, outbox, _, suspension = _setup(log)
    actions.rows[suspension.id] = replace(actions.rows[suspension.id], age_check_outcome="expired")

    with pytest.raises(AdminReportAgeCheckNotPendingError):
        asyncio.run(use_case.execute(STAFF, suspension.id, _command(AgeCheckOutcome.REFUTED)))

    assert log == ["rollback"]
    assert outbox.events == []


def test_a_blank_reason_is_refused_before_any_read() -> None:
    log: list[str] = []
    use_case, _, _, _, _, suspension = _setup(log)

    with pytest.raises(AdminReportRuleRequiredError):
        asyncio.run(use_case.execute(STAFF, suspension.id, _command(AgeCheckOutcome.REFUTED, "  ")))

    assert log == []


def test_an_unknown_action_is_not_found() -> None:
    log: list[str] = []
    use_case, _, _, _, _, _ = _setup(log)
    use_case._admin_actions = _AdminActions(None)  # type: ignore[assignment]

    with pytest.raises(ReportDecisionNotFoundError):
        asyncio.run(use_case.execute(STAFF, uuid4(), _command(AgeCheckOutcome.REFUTED)))

    assert log == ["rollback"]
