import asyncio
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.common.events.envelope import DomainEvent
from app.modules.reports.application.use_cases.close_answered_cases import (
    CloseAnsweredCasesUseCase,
)
from app.modules.reports.domain.entities import CaseToClose
from app.modules.reports.domain.enums import (
    CaseKind,
    CaseOutcome,
    CaseStatus,
    CloseReason,
    Severity,
)

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
REPORTER = uuid4()


def _case(**changes: object) -> CaseToClose:
    values: dict[str, object] = {
        "id": uuid4(),
        "case_number": "KZ-2026-000001",
        "kind": CaseKind.REPORT,
        "status": CaseStatus.ANSWERED,
        "severity": Severity.S3,
        "reporter_user_id": REPORTER,
        "reporter_email": None,
        "outcome": CaseOutcome.NO_VIOLATION_FOUND,
        "appeal_outcome": None,
        "appeal_until": NOW - timedelta(minutes=1),
        "has_permanent_ban": False,
        "retained_media_ids": (),
    }
    values.update(changes)
    return CaseToClose(**values)  # type: ignore[arg-type]


@dataclass
class FakeCases:
    cases: dict[UUID, CaseToClose]
    closed: list[tuple[UUID, CloseReason, datetime, datetime]] = field(default_factory=list)
    failing: set[UUID] = field(default_factory=set)

    async def list_answered_due(self, now: datetime, limit: int) -> Sequence[UUID]:
        return list(self.cases)[:limit]

    async def lock_case(self, case_id: UUID) -> CaseToClose | None:
        return self.cases.get(case_id)

    async def close(
        self,
        case_id: UUID,
        reason: CloseReason,
        retention_until: datetime,
        closed_at: datetime,
        appeal_outcome: object = None,
    ) -> None:
        if case_id in self.failing:
            raise RuntimeError("boom")
        self.closed.append((case_id, reason, retention_until, closed_at))


class FakeMedia:
    def __init__(self) -> None:
        self.retained: list[tuple[tuple[UUID, ...], datetime, str]] = []

    async def retain(
        self, session: Any, media_ids: Collection[UUID], until: datetime, reason: str
    ) -> None:
        self.retained.append((tuple(media_ids), until, reason))


class FakeOutbox:
    def __init__(self) -> None:
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> None:
        self.events.append(event)


class FakeSession:
    """`begin_nested` as an async context manager; an exception passes through it."""

    def begin_nested(self) -> FakeSession:
        return self

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


def _run(cases: FakeCases, media: FakeMedia | None = None, outbox: FakeOutbox | None = None):
    use_case = CloseAnsweredCasesUseCase(
        cases,  # type: ignore[arg-type]
        media or FakeMedia(),  # type: ignore[arg-type]
        outbox or FakeOutbox(),  # type: ignore[arg-type]
        FakeSession(),  # type: ignore[arg-type]
        clock=lambda: NOW,
    )
    return asyncio.run(use_case.execute())


def test_an_answered_case_past_its_window_is_closed_with_retention_and_an_event() -> None:
    case = _case(retained_media_ids=(uuid4(),))
    cases, media, outbox = FakeCases({case.id: case}), FakeMedia(), FakeOutbox()

    result = _run(cases, media, outbox)

    assert (result.closed, result.failed) == (1, 0)
    case_id, reason, retention_until, closed_at = cases.closed[0]
    assert (case_id, reason, closed_at) == (case.id, CloseReason.APPEAL_WINDOW_ELAPSED, NOW)
    assert retention_until == datetime(2027, 12, 1, 10, 0, tzinfo=UTC)
    assert media.retained == [(case.retained_media_ids, retention_until, "report_case_retention")]
    (event,) = outbox.events
    assert event.name == "reports.case.status_changed"
    assert event.payload["previous_status"] == "answered" and event.payload["status"] == "closed"
    assert event.payload["notify_subject_user_id"] == REPORTER


def test_high_severity_and_a_permanent_ban_keep_the_case_36_months() -> None:
    high = _case(severity=Severity.S1)
    banned = _case(has_permanent_ban=True)
    cases = FakeCases({high.id: high, banned.id: banned})

    _run(cases)

    assert {entry[2] for entry in cases.closed} == {datetime(2029, 12, 1, 10, 0, tzinfo=UTC)}


def test_a_case_that_changed_since_the_list_is_skipped() -> None:
    appealed = _case(status=CaseStatus.APPEALED)
    window_open = _case(appeal_until=NOW + timedelta(days=1))
    cases = FakeCases({appealed.id: appealed, window_open.id: window_open})
    outbox = FakeOutbox()

    result = _run(cases, outbox=outbox)

    assert (result.closed, result.failed) == (0, 0)
    assert cases.closed == [] and outbox.events == []


def test_one_failing_case_does_not_stop_the_others() -> None:
    bad, good = _case(), _case()
    cases = FakeCases({bad.id: bad, good.id: good}, failing={bad.id})

    result = _run(cases)

    assert (result.closed, result.failed) == (1, 1)
    assert [entry[0] for entry in cases.closed] == [good.id]


def test_a_staff_opened_case_notifies_nobody() -> None:
    case = _case(kind=CaseKind.STAFF_REPORT)
    outbox = FakeOutbox()

    _run(FakeCases({case.id: case}), outbox=outbox)

    assert outbox.events[0].payload["notify_subject_user_id"] is None
