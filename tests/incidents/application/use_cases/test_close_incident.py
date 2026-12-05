"""`CloseIncidentUseCase` with in-memory doubles: the incident row is locked before anything is
decided, the writes run lock → steps → close → event → answer → audit → commit, the clock is
read once, and a refused close writes nothing (story 23-6)."""

import asyncio
from dataclasses import replace
from datetime import datetime
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.events.envelope import DomainEvent
from app.modules.incidents.application.dto import CloseIncidentCommand
from app.modules.incidents.application.use_cases.close_incident import CloseIncidentUseCase
from app.modules.incidents.domain.entities import Incident, IncidentStep
from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStatus,
    IncidentStepKind,
)
from app.modules.incidents.domain.exceptions import (
    IncidentClosedError,
    IncidentNotFoundError,
    IncidentStepsIncompleteError,
)
from tests.incidents.application.use_cases.test_record_step import (
    NOW,
    AuditSpy,
    CredentialsFake,
    IncidentRepositoryFake,
    PeopleFake,
    UnitOfWorkSpy,
    _incident,
)

ROOT_CAUSE = "Export link shared with +77001234567 by mistake"
FIX = "Links expire after one hour"


class CloseRepositoryFake(IncidentRepositoryFake):
    def __init__(self, log: list[str], incident: Incident | None) -> None:
        super().__init__(log, incident)
        self.closes: list[dict[str, Any]] = []

    async def list_steps(self, incident_id: UUID) -> list[IncidentStep]:
        self._log.append("steps")
        return list(self.steps)

    async def close_incident(self, incident_id: UUID, **values: Any) -> None:
        self._log.append("close")
        self.closes.append(values)
        assert self.incident is not None
        self.incident = replace(self.incident, status=IncidentStatus.CLOSED, **values)


class OutboxSpy:
    def __init__(self, log: list[str]) -> None:
        self._log = log
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> Any:
        self._log.append("emit")
        self.events.append(event)


def _step(incident_id: UUID, kind: IncidentStepKind) -> IncidentStep:
    return IncidentStep(
        id=uuid4(),
        incident_id=incident_id,
        kind=kind,
        done_at=NOW,
        note=None,
        evidence_ref=None,
        classification=None,
        recorded_by=uuid4(),
        recorded_at=NOW,
    )


class Harness:
    def __init__(
        self,
        incident: Incident | None,
        *,
        steps: tuple[IncidentStepKind, ...] = (),
        audit_fails: bool = False,
    ) -> None:
        self.log: list[str] = []
        self.incidents = CloseRepositoryFake(self.log, incident)
        if incident is not None:
            self.incidents.steps = [_step(incident.id, kind) for kind in steps]
        self.audit = AuditSpy(self.log, fail=audit_fails)
        self.outbox = OutboxSpy(self.log)
        self.principal = StaffPrincipal(uuid4(), uuid4(), StaffRole.ADMIN, 1)
        self.clock_reads = 0

        def clock() -> datetime:
            self.clock_reads += 1
            return NOW

        self.use_case = CloseIncidentUseCase(
            cast(Any, self.incidents),
            PeopleFake(),
            cast(Any, self.outbox),
            AdminAuditContext(
                service=cast(Any, self.audit),
                session_maker=cast(Any, None),
                credentials=cast(Any, CredentialsFake()),
            ),
            cast(AsyncSession, object()),
            UnitOfWorkSpy(self.log),
            clock=clock,
        )

    def run(self, justification: str | None = None, incident_id: UUID | None = None) -> Any:
        incident = self.incidents.incident
        target = incident_id or (incident.id if incident else uuid4())
        command = CloseIncidentCommand(
            root_cause=ROOT_CAUSE, fix=FIX, not_breach_justification=justification
        )
        return asyncio.run(self.use_case.execute(self.principal, target, command))


def _complete_breach() -> Incident:
    return _incident(
        status=IncidentStatus.REMEDIATED,
        classification=IncidentClassification.PERSONAL_DATA_BREACH,
        authority_notified_at=NOW,
        users_notified_at=NOW,
    )


def test_a_complete_breach_closes_in_lock_order_with_one_clock_read() -> None:
    harness = Harness(_complete_breach(), steps=(IncidentStepKind.REMEDIATE,))

    result = harness.run("Not stored for a breach")

    assert harness.log == ["lock", "steps", "close", "emit", "read", "steps", "audit", "commit"]
    assert harness.clock_reads == 1
    assert result.status is IncidentStatus.CLOSED
    assert harness.incidents.closes == [
        {
            "root_cause": ROOT_CAUSE,
            "fix": FIX,
            "not_breach_justification": None,
            "closed_at": NOW,
            "closed_by": harness.principal.user_id,
        }
    ]
    [event] = harness.outbox.events
    assert event.name == "incidents.incident.closed"
    assert dict(event.payload)["closed_at"] == NOW
    assert dict(event.payload)["classification"] == "personal_data_breach"
    [action] = harness.audit.actions
    assert action.action == "incidents.incident.close"
    assert action.details is not None
    assert action.details["previous_status"] == "remediated"
    assert ROOT_CAUSE not in repr(action)
    assert FIX not in repr(action)


@pytest.mark.parametrize(
    "overrides",
    [
        {"authority_notified_at": None},
        {"users_notified_at": None},
    ],
)
def test_a_breach_without_authority_or_users_is_incomplete(overrides: dict[str, Any]) -> None:
    harness = Harness(replace(_complete_breach(), **overrides), steps=(IncidentStepKind.REMEDIATE,))

    with pytest.raises(IncidentStepsIncompleteError):
        harness.run()

    assert harness.log == ["lock", "steps", "rollback"]


def test_a_breach_without_a_remediate_step_is_incomplete() -> None:
    harness = Harness(_complete_breach(), steps=(IncidentStepKind.CONTAIN,))

    with pytest.raises(IncidentStepsIncompleteError):
        harness.run()

    assert harness.incidents.closes == []
    assert harness.outbox.events == []


def test_a_not_a_breach_closes_from_open_with_its_justification() -> None:
    harness = Harness(_incident(classification=IncidentClassification.NOT_PERSONAL_DATA_BREACH))

    result = harness.run("Only synthetic accounts were affected")

    assert result.status is IncidentStatus.CLOSED
    assert harness.incidents.closes[0]["not_breach_justification"] == (
        "Only synthetic accounts were affected"
    )
    assert harness.audit.actions[0].details["previous_status"] == "open"  # type: ignore[index]


def test_a_not_a_breach_without_a_justification_is_incomplete() -> None:
    harness = Harness(_incident(classification=IncidentClassification.NOT_PERSONAL_DATA_BREACH))

    with pytest.raises(IncidentStepsIncompleteError):
        harness.run("  ")

    assert harness.incidents.closes == []


def test_a_closed_incident_is_not_closed_again() -> None:
    harness = Harness(
        _incident(
            status=IncidentStatus.CLOSED,
            classification=IncidentClassification.NOT_PERSONAL_DATA_BREACH,
            closed_at=NOW,
            closed_by=uuid4(),
        )
    )

    with pytest.raises(IncidentClosedError):
        harness.run("Justification")

    assert harness.log == ["lock", "steps", "rollback"]


def test_an_unknown_incident_is_not_found() -> None:
    harness = Harness(None)

    with pytest.raises(IncidentNotFoundError):
        harness.run(incident_id=uuid4())

    assert harness.log == ["lock", "rollback"]


def test_a_failing_audit_rolls_the_close_back() -> None:
    harness = Harness(_complete_breach(), steps=(IncidentStepKind.REMEDIATE,), audit_fails=True)

    with pytest.raises(RuntimeError):
        harness.run()

    assert harness.log[-2:] == ["audit", "rollback"]
    assert "commit" not in harness.log
