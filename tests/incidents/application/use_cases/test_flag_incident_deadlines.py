"""`FlagIncidentDeadlinesUseCase` with in-memory doubles: the clock is read once, each flag is
claimed before its alert, a lost claim sends nothing, a late run sends the overdue alert only,
and the alert carries the number and id only (story 23-7; BRQ-13 A14, NFR-11)."""

import asyncio
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import StaffRole
from app.modules.incidents.application.use_cases.flag_incident_deadlines import (
    FlagIncidentDeadlinesResult,
    FlagIncidentDeadlinesUseCase,
)
from app.modules.incidents.domain.entities import DeadlineCandidate

DISCOVERED = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
AUTHORITY_DUE = DISCOVERED + timedelta(days=1)
POINT_75 = DISCOVERED + timedelta(hours=18)
SESSION = cast(AsyncSession, object())


def _candidate(number: str = "INC-2026-001", **changes: Any) -> DeadlineCandidate:
    candidate = DeadlineCandidate(
        id=uuid4(),
        incident_number=number,
        discovered_at=DISCOVERED,
        authority_due_at=AUTHORITY_DUE,
        alerted_75_at=None,
        overdue_alerted_at=None,
    )
    return replace(candidate, **changes)


@dataclass
class Mark:
    incident_id: UUID
    alerted_75_at: datetime | None
    overdue_alerted_at: datetime | None


class FakeDeadlines:
    def __init__(
        self, candidates: Sequence[DeadlineCandidate], *, lost: frozenset[UUID] = frozenset()
    ) -> None:
        self.candidates = list(candidates)
        self.lost = lost
        self.listed_at: list[datetime] = []
        self.marks: list[Mark] = []
        self.log: list[str] = []

    async def list_deadline_candidates(
        self, now: datetime, limit: int
    ) -> Sequence[DeadlineCandidate]:
        self.listed_at.append(now)
        return self.candidates[:limit]

    async def mark_deadline(
        self,
        incident_id: UUID,
        *,
        alerted_75_at: datetime | None,
        overdue_alerted_at: datetime | None,
    ) -> bool:
        self.log.append(f"mark:{incident_id}")
        if incident_id in self.lost:
            return False
        self.marks.append(Mark(incident_id, alerted_75_at, overdue_alerted_at))
        return True


class RecordingAlerts:
    def __init__(self, log: list[str], *, fail: bool = False) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.log = log
        self.fail = fail

    async def send(
        self,
        session: AsyncSession,
        alert_type: str,
        roles: Collection[StaffRole],
        object_type: str | None,
        object_id: UUID | None,
        params: Mapping[str, str],
    ) -> None:
        if self.fail:
            raise RuntimeError("alert store unavailable")
        self.log.append(f"alert:{object_id}")
        self.calls.append((session, alert_type, tuple(roles), object_type, object_id, dict(params)))


class OnceClock:
    def __init__(self, at: datetime) -> None:
        self.at = at
        self.reads = 0

    def __call__(self) -> datetime:
        self.reads += 1
        return self.at


def _run(
    deadlines: FakeDeadlines, now: datetime, *, fail: bool = False
) -> tuple[FlagIncidentDeadlinesResult, RecordingAlerts, OnceClock]:
    alerts = RecordingAlerts(deadlines.log, fail=fail)
    clock = OnceClock(now)
    result = asyncio.run(FlagIncidentDeadlinesUseCase(deadlines, alerts, SESSION, clock).execute())
    return result, alerts, clock


def test_at_75_percent_the_flag_is_set_and_staff_get_the_75_alert() -> None:
    candidate = _candidate()
    deadlines = FakeDeadlines([candidate])

    result, alerts, clock = _run(deadlines, POINT_75)

    assert result == FlagIncidentDeadlinesResult(deadline_75=1, overdue=0)
    assert deadlines.marks == [Mark(candidate.id, POINT_75, None)]
    assert alerts.calls == [
        (
            SESSION,
            "incident_deadline_75",
            ("super_admin", "admin"),
            "incident",
            candidate.id,
            {"incident_number": "INC-2026-001", "due_at": AUTHORITY_DUE.isoformat()},
        )
    ]
    assert deadlines.log == [f"mark:{candidate.id}", f"alert:{candidate.id}"]
    assert clock.reads == 1 and deadlines.listed_at == [POINT_75]


def test_at_the_deadline_the_overdue_flag_is_set_and_staff_get_the_overdue_alert() -> None:
    candidate = _candidate(alerted_75_at=POINT_75)
    deadlines = FakeDeadlines([candidate])

    result, alerts, _ = _run(deadlines, AUTHORITY_DUE)

    assert result == FlagIncidentDeadlinesResult(deadline_75=0, overdue=1)
    assert deadlines.marks == [Mark(candidate.id, None, AUTHORITY_DUE)]
    assert [call[1] for call in alerts.calls] == ["incident_overdue"]


def test_a_late_run_sets_both_flags_and_sends_only_the_overdue_alert() -> None:
    candidate = _candidate()
    deadlines = FakeDeadlines([candidate])
    late = AUTHORITY_DUE + timedelta(hours=3)

    result, alerts, _ = _run(deadlines, late)

    assert result == FlagIncidentDeadlinesResult(deadline_75=0, overdue=1)
    assert deadlines.marks == [Mark(candidate.id, late, late)]
    assert [call[1] for call in alerts.calls] == ["incident_overdue"]


def test_a_lost_claim_sends_no_alert() -> None:
    lost = _candidate("INC-2026-001")
    kept = _candidate("INC-2026-002")
    deadlines = FakeDeadlines([lost, kept], lost=frozenset({lost.id}))

    result, alerts, _ = _run(deadlines, POINT_75)

    assert result == FlagIncidentDeadlinesResult(deadline_75=1, overdue=0)
    assert [call[4] for call in alerts.calls] == [kept.id]


def test_a_candidate_with_nothing_due_is_not_touched() -> None:
    deadlines = FakeDeadlines([_candidate(alerted_75_at=POINT_75)])

    result, alerts, _ = _run(deadlines, POINT_75 + timedelta(hours=1))

    assert result == FlagIncidentDeadlinesResult(deadline_75=0, overdue=0)
    assert deadlines.log == [] and alerts.calls == []


def test_a_failing_alert_fails_the_run_so_the_flag_rolls_back_with_it() -> None:
    deadlines = FakeDeadlines([_candidate()])

    with pytest.raises(RuntimeError):
        _run(deadlines, POINT_75, fail=True)
