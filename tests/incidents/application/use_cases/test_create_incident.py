"""`CreateIncidentUseCase` with in-memory doubles: the clock is read once, a future discovery is
refused before any write, and the writes run in the lock order counter → incident → outbox →
audit → commit (story 23-2)."""

import asyncio
from collections.abc import Collection, Mapping, Sequence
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
from app.common.events.envelope import DomainEvent
from app.common.pagination.schemas import SortingMethod
from app.modules.incidents.application.dto import CreateIncidentCommand
from app.modules.incidents.application.use_cases.create_incident import CreateIncidentUseCase
from app.modules.incidents.domain.entities import (
    Incident,
    IncidentListFilter,
    IncidentStep,
    IncidentSummary,
    IncidentUserNotice,
    NewIncident,
)
from app.modules.incidents.domain.enums import IncidentClassification, IncidentStatus
from app.modules.incidents.domain.exceptions import IncidentDiscoveredInFutureError

NOW = datetime(2026, 12, 31, 19, 30, tzinfo=UTC)  # 1 January 2027 00:30 in Almaty
DESCRIPTION = "Private description naming a third party +77001234567"


class Log:
    def __init__(self) -> None:
        self.steps: list[str] = []


class IncidentRepositoryFake:
    def __init__(self, log: Log) -> None:
        self._log = log
        self.counters: dict[int, int] = {}
        self.incidents: dict[UUID, NewIncident] = {}

    async def take_next_sequence(self, year: int) -> int:
        self._log.steps.append(f"counter:{year}")
        self.counters[year] = self.counters.get(year, 0) + 1
        return self.counters[year]

    async def insert_incident(self, incident: NewIncident) -> None:
        self._log.steps.append("insert")
        self.incidents[incident.id] = incident

    async def get_incident(self, incident_id: UUID) -> Incident | None:
        new = self.incidents.get(incident_id)
        if new is None:
            return None
        draft = new.draft
        return Incident(
            id=new.id,
            incident_number=new.incident_number,
            title=draft.title,
            description=draft.description,
            discovered_at=draft.discovered_at,
            registered_at=new.registered_at,
            registered_by=new.registered_by,
            responsible_person=draft.responsible_person,
            systems=draft.systems,
            data_categories=draft.data_categories,
            subjects_count_estimate=draft.subjects_count_estimate,
            consequences=draft.consequences,
            authority_due_at=new.authority_due_at,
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

    async def list_steps(self, incident_id: UUID) -> Sequence[IncidentStep]:
        return []

    async def list_user_notices(self, incident_id: UUID) -> Sequence[IncidentUserNotice]:
        return []

    async def list_page(
        self,
        incident_filter: IncidentListFilter,
        *,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[Sequence[IncidentSummary], int]:
        raise AssertionError("not used")


class CalendarFake:
    def __init__(self) -> None:
        self.calls: list[tuple[datetime, int]] = []

    async def add_working_days(self, start: datetime, days: int) -> datetime:
        self.calls.append((start, days))
        return start + timedelta(days=3)

    async def is_working_day(self, day: object) -> bool:
        return True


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

    async def search_by_display_name(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[PersonRefValue], int]:
        raise AssertionError("not used")


class OutboxSpy:
    def __init__(self, log: Log) -> None:
        self._log = log
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> Any:
        self._log.steps.append("emit")
        self.events.append(event)

    async def request_job(self, request: object) -> UUID:
        raise AssertionError("registration requests no job")


class AuditSpy:
    def __init__(self, log: Log, *, fail: bool = False) -> None:
        self._log = log
        self._fail = fail
        self.actions: list[AuditActionInput] = []

    async def record_action(self, session: AsyncSession, entry: AuditActionInput) -> UUID:
        self._log.steps.append("audit")
        if self._fail:
            raise RuntimeError("audit down")
        self.actions.append(entry)
        return uuid4()

    async def record_access(self, session: AsyncSession, entry: AuditAccessInput) -> UUID:
        raise AssertionError("registration is not access-logged")


class CredentialsFake:
    async def get_staff_accounts(self, user_ids: Sequence[UUID]) -> dict[UUID, Any]:
        return {user_id: type("Account", (), {"is_emergency": False})() for user_id in user_ids}


class UnitOfWorkSpy:
    def __init__(self, log: Log) -> None:
        self._log = log

    async def commit(self) -> None:
        self._log.steps.append("commit")

    async def rollback(self) -> None:
        self._log.steps.append("rollback")


class Harness:
    def __init__(self, *, audit_fails: bool = False) -> None:
        self.log = Log()
        self.incidents = IncidentRepositoryFake(self.log)
        self.calendar = CalendarFake()
        self.outbox = OutboxSpy(self.log)
        self.audit = AuditSpy(self.log, fail=audit_fails)
        self.clock_reads = 0

        def clock() -> datetime:
            self.clock_reads += 1
            return NOW

        self.use_case = CreateIncidentUseCase(
            cast(Any, self.incidents),
            self.calendar,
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


def _principal() -> StaffPrincipal:
    return StaffPrincipal(uuid4(), uuid4(), StaffRole.ADMIN, 1)


def _command(discovered_at: datetime) -> CreateIncidentCommand:
    return CreateIncidentCommand(
        title="Leaked export",
        description=DESCRIPTION,
        discovered_at=discovered_at,
        responsible_person="Responsible Person",
        systems=("backend",),
        data_categories=("phone",),
        subjects_count_estimate=12,
        consequences="Phones exposed",
    )


def test_registration_writes_in_lock_order_and_numbers_by_the_almaty_year() -> None:
    harness = Harness()
    principal = _principal()
    discovered_at = NOW - timedelta(hours=2)

    result = asyncio.run(harness.use_case.execute(principal, _command(discovered_at)))

    assert harness.log.steps == ["counter:2027", "insert", "emit", "audit", "commit"]
    assert harness.clock_reads == 1
    assert harness.calendar.calls == [(discovered_at, 1)]
    assert result.incident_number == "INC-2027-001"
    assert result.registered_at == NOW
    assert result.authority_due_at == discovered_at + timedelta(days=3)
    assert result.status is IncidentStatus.OPEN
    assert result.classification is IncidentClassification.UNDETERMINED
    assert result.registered_by.user_id == principal.user_id
    assert result.registered_by.display_name == "Anna Admin"
    assert [item.done for item in result.checklist] == [False] * 6
    [event] = harness.outbox.events
    assert event.name == "incidents.incident.registered"
    assert event.aggregate_id == result.incident_id
    [action] = harness.audit.actions
    assert action.action == "incidents.incident.create"
    assert action.object_id == result.incident_id
    assert action.details == {"incident_number": "INC-2027-001"}
    assert DESCRIPTION not in repr(action) and DESCRIPTION not in repr(event)


def test_the_next_registration_takes_the_next_number() -> None:
    harness = Harness()

    asyncio.run(harness.use_case.execute(_principal(), _command(NOW)))
    second = asyncio.run(harness.use_case.execute(_principal(), _command(NOW)))

    assert second.incident_number == "INC-2027-002"


def test_a_future_discovery_is_refused_before_any_write() -> None:
    harness = Harness()

    with pytest.raises(IncidentDiscoveredInFutureError):
        asyncio.run(harness.use_case.execute(_principal(), _command(NOW + timedelta(seconds=1))))

    assert harness.log.steps == []
    assert harness.calendar.calls == []


def test_a_failing_audit_rolls_the_registration_back() -> None:
    harness = Harness(audit_fails=True)

    with pytest.raises(RuntimeError):
        asyncio.run(harness.use_case.execute(_principal(), _command(NOW)))

    assert harness.log.steps == ["counter:2027", "insert", "emit", "audit", "rollback"]
