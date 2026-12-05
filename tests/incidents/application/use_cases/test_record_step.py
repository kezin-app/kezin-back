"""`RecordStepUseCase` with in-memory doubles: the incident row is locked before anything is
decided, the writes run lock → step → lifecycle → answer → audit → commit, the clock is read
once, and a refused step writes nothing (story 23-3)."""

import asyncio
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.audit import AuditAccessInput, AuditActionInput
from app.common.contracts.people import PersonRefValue
from app.modules.incidents.application.dto import RecordStepCommand
from app.modules.incidents.application.use_cases.record_step import RecordStepUseCase
from app.modules.incidents.domain.entities import Incident, IncidentStep, IncidentUserNotice
from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStatus,
    IncidentStepKind,
)
from app.modules.incidents.domain.exceptions import (
    IncidentClassificationRequiredError,
    IncidentClosedError,
    IncidentNotFoundError,
    IncidentStepOrderInvalidError,
)

NOW = datetime(2026, 12, 2, 6, 0, tzinfo=UTC)
NOTE = "Call with a third party +77001234567"


def _incident(**overrides: Any) -> Incident:
    incident = Incident(
        id=uuid4(),
        incident_number="INC-2026-001",
        title="Leaked export",
        description="Description",
        discovered_at=NOW - timedelta(hours=3),
        registered_at=NOW - timedelta(hours=2),
        registered_by=uuid4(),
        responsible_person="Responsible Person",
        systems=("backend",),
        data_categories=("phone",),
        subjects_count_estimate=3,
        consequences=None,
        authority_due_at=NOW + timedelta(days=1),
        status=IncidentStatus.OPEN,
        classification=IncidentClassification.UNDETERMINED,
        alerted_75_at=None,
        overdue_alerted_at=None,
        authority_notified_at=None,
        users_notified_at=None,
        root_cause=None,
        fix=None,
        not_breach_justification=None,
        closed_at=None,
        closed_by=None,
    )
    return replace(incident, **overrides)


class IncidentRepositoryFake:
    def __init__(self, log: list[str], incident: Incident | None) -> None:
        self._log = log
        self.incident = incident
        self.steps: list[IncidentStep] = []
        self.lifecycle_updates: list[dict[str, Any]] = []

    async def get_incident_for_update(self, incident_id: UUID) -> Incident | None:
        self._log.append("lock")
        return self.incident if self.incident and self.incident.id == incident_id else None

    async def get_incident(self, incident_id: UUID) -> Incident | None:
        self._log.append("read")
        return self.incident

    async def insert_step(self, step: IncidentStep) -> None:
        self._log.append(f"step:{step.kind.value}")
        self.steps.append(step)

    async def update_lifecycle(self, incident_id: UUID, **values: Any) -> None:
        self._log.append("lifecycle")
        self.lifecycle_updates.append(values)
        assert self.incident is not None
        changes: dict[str, Any] = {"status": values["status"]}
        if values["classification"] is not None:
            changes["classification"] = values["classification"]
        if values["authority_notified_at"] is not None:
            changes["authority_notified_at"] = values["authority_notified_at"]
        self.incident = replace(self.incident, **changes)

    async def list_steps(self, incident_id: UUID) -> Sequence[IncidentStep]:
        return list(self.steps)

    async def list_user_notices(self, incident_id: UUID) -> Sequence[IncidentUserNotice]:
        return []


class PeopleFake:
    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        return {
            user_id: PersonRefValue(
                user_id=user_id,
                display_name="Anna Admin",
                avatar=None,
                is_deleted=False,
                is_commercial=False,
            )
            for user_id in user_ids
        }


class AuditSpy:
    def __init__(self, log: list[str], *, fail: bool = False) -> None:
        self._log = log
        self._fail = fail
        self.actions: list[AuditActionInput] = []

    async def record_action(self, session: AsyncSession, entry: AuditActionInput) -> UUID:
        self._log.append("audit")
        if self._fail:
            raise RuntimeError("audit down")
        self.actions.append(entry)
        return uuid4()

    async def record_access(self, session: AsyncSession, entry: AuditAccessInput) -> UUID:
        raise AssertionError("not access-logged")


class CredentialsFake:
    async def get_staff_accounts(self, user_ids: Sequence[UUID]) -> dict[UUID, Any]:
        return {user_id: type("Account", (), {"is_emergency": False})() for user_id in user_ids}


class UnitOfWorkSpy:
    def __init__(self, log: list[str]) -> None:
        self._log = log

    async def commit(self) -> None:
        self._log.append("commit")

    async def rollback(self) -> None:
        self._log.append("rollback")


class Harness:
    def __init__(self, incident: Incident | None, *, audit_fails: bool = False) -> None:
        self.log: list[str] = []
        self.incidents = IncidentRepositoryFake(self.log, incident)
        self.audit = AuditSpy(self.log, fail=audit_fails)
        self.clock_reads = 0

        def clock() -> datetime:
            self.clock_reads += 1
            return NOW

        self.use_case = RecordStepUseCase(
            cast(Any, self.incidents),
            PeopleFake(),
            AdminAuditContext(
                service=cast(Any, self.audit),
                session_maker=cast(Any, None),
                credentials=cast(Any, CredentialsFake()),
            ),
            cast(AsyncSession, object()),
            UnitOfWorkSpy(self.log),
            clock=clock,
        )

    def run(
        self,
        kind: IncidentStepKind,
        *,
        classification: IncidentClassification | None = None,
        incident_id: UUID | None = None,
        done_at: datetime = NOW - timedelta(minutes=5),
    ) -> Any:
        target = incident_id or (self.incidents.incident.id if self.incidents.incident else uuid4())
        command = RecordStepCommand(
            kind=kind,
            done_at=done_at,
            note=NOTE,
            evidence_ref="ticket-42",
            classification=classification,
        )
        return asyncio.run(self.use_case.execute(_principal(), target, command))


def _principal() -> StaffPrincipal:
    return StaffPrincipal(uuid4(), uuid4(), StaffRole.ADMIN, 1)


def test_contain_locks_first_then_writes_and_audits_last() -> None:
    harness = Harness(_incident())

    result = harness.run(IncidentStepKind.CONTAIN)

    assert harness.log == ["lock", "step:contain", "lifecycle", "read", "audit", "commit"]
    assert harness.clock_reads == 1
    assert result.status is IncidentStatus.CONTAINED
    [step] = harness.incidents.steps
    assert step.recorded_at == NOW
    assert step.classification is None
    [action] = harness.audit.actions
    assert action.action == "incidents.incident.record_step"
    assert action.details is not None
    assert action.details["kind"] == "contain"
    assert action.details["status"] == "contained"
    assert NOTE not in repr(action)


def test_assess_stores_the_classification_on_the_step_and_the_incident() -> None:
    harness = Harness(_incident())

    result = harness.run(
        IncidentStepKind.ASSESS, classification=IncidentClassification.PERSONAL_DATA_BREACH
    )

    assert result.classification is IncidentClassification.PERSONAL_DATA_BREACH
    assert result.status is IncidentStatus.OPEN
    assert harness.incidents.steps[0].classification is IncidentClassification.PERSONAL_DATA_BREACH


def test_notify_authority_sets_the_time_of_the_step() -> None:
    harness = Harness(_incident(status=IncidentStatus.CONTAINED))
    done_at = NOW - timedelta(minutes=30)

    result = harness.run(IncidentStepKind.NOTIFY_AUTHORITY, done_at=done_at)

    assert result.status is IncidentStatus.AUTHORITY_NOTIFIED
    assert result.authority_notified_at == done_at


def test_a_note_writes_the_step_without_touching_the_incident() -> None:
    harness = Harness(_incident(status=IncidentStatus.CONTAINED))

    harness.run(IncidentStepKind.NOTE)

    assert harness.log == ["lock", "step:note", "read", "audit", "commit"]
    assert harness.incidents.lifecycle_updates == []


def test_notify_users_is_not_recordable_here() -> None:
    harness = Harness(_incident(status=IncidentStatus.CONTAINED))

    with pytest.raises(IncidentStepOrderInvalidError):
        harness.run(IncidentStepKind.NOTIFY_USERS)

    assert harness.log == []


@pytest.mark.parametrize(
    ("incident", "kind", "error"),
    [
        (_incident(), IncidentStepKind.REMEDIATE, IncidentStepOrderInvalidError),
        (_incident(), IncidentStepKind.ASSESS, IncidentClassificationRequiredError),
        (
            _incident(status=IncidentStatus.CLOSED, closed_at=NOW, closed_by=uuid4()),
            IncidentStepKind.NOTE,
            IncidentClosedError,
        ),
    ],
)
def test_a_refused_step_writes_nothing(
    incident: Incident, kind: IncidentStepKind, error: type[Exception]
) -> None:
    harness = Harness(incident)

    with pytest.raises(error):
        harness.run(kind)

    assert harness.log == ["lock", "rollback"]


def test_an_unknown_incident_is_not_found() -> None:
    harness = Harness(_incident())

    with pytest.raises(IncidentNotFoundError):
        harness.run(IncidentStepKind.NOTE, incident_id=uuid4())

    assert harness.log == ["lock", "rollback"]


def test_a_failing_audit_rolls_the_step_back() -> None:
    harness = Harness(_incident(), audit_fails=True)

    with pytest.raises(RuntimeError):
        harness.run(IncidentStepKind.CONTAIN)

    assert harness.log[-2:] == ["audit", "rollback"]
