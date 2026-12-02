import asyncio
from datetime import datetime
from uuid import UUID, uuid4

import pytest

from app.modules.reports.application.use_cases.create_invitation_spam_report import (
    CreateInvitationSpamReportUseCase,
)
from app.modules.reports.domain.exceptions import (
    CannotReportOwnContentError,
    ReportTargetNotFoundError,
)
from tests.reports.application.fakes import FakeDecisions
from tests.reports.application.use_cases.test_create_report import (
    NOW,
    OWNER,
    REPORTER,
    FakeCases,
    FakeCompletion,
    FakeMedia,
    FakeNumbers,
    FakeOutbox,
    FakeReader,
    FakeUow,
    _snapshot,
)
from tests.reports.application.use_cases.test_create_report import (
    _record as _case_record,
)


class SpamCases(FakeCases):
    """Counts the cases the sender already has in the window."""

    count = 0
    grouped_by_sender: list[tuple[UUID, UUID | None]]

    async def group_on_sender(
        self, case_id: UUID, sender_user_id: UUID | None, due_at: datetime
    ) -> None:
        self.grouped_by_sender = [
            *getattr(self, "grouped_by_sender", []),
            (case_id, sender_user_id),
        ]

    async def count_invitation_spam(self, sender_user_id: UUID, since: datetime) -> int:
        return self.count


def _run(
    cases: SpamCases, decisions: FakeDecisions, outbox: FakeOutbox, snapshot=None, reporter=REPORTER
):  # type: ignore[no-untyped-def]
    reader = FakeReader(snapshot if snapshot is not None else _snapshot(target_type="invitation"))
    use_case = CreateInvitationSpamReportUseCase(
        cases,  # type: ignore[arg-type]
        FakeNumbers(),  # type: ignore[arg-type]
        decisions,  # type: ignore[arg-type]
        {"invitation": reader},  # type: ignore[dict-item]
        FakeMedia(),  # type: ignore[arg-type]
        outbox,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        FakeUow(),
        clock=lambda: NOW,
    )
    return asyncio.run(use_case.execute(reporter, uuid4(), FakeCompletion()))  # type: ignore[arg-type]


def test_the_case_joins_the_sender_file_and_two_reports_apply_no_cooldown() -> None:
    cases, decisions, outbox = SpamCases(), FakeDecisions(), FakeOutbox()
    cases.count = 2

    stored = _run(cases, decisions, outbox)

    assert stored.status_code == 201
    assert cases.grouped_by_sender[0][1] == OWNER and cases.grouped == []
    assert [e.name for e in outbox.events] == ["reports.case.created"]
    assert decisions.rows == {}


def test_the_third_report_in_30_days_applies_the_cooldown_once() -> None:
    cases, decisions, outbox = SpamCases(), FakeDecisions(), FakeOutbox()
    cases.count = 3

    _run(cases, decisions, outbox)
    cases.existing = None
    _run(cases, decisions, outbox)

    (decision,) = decisions.rows.values()
    assert decision.user_id == OWNER and decision.decision_type.value == "invitation_cooldown"
    assert (decision.metric_value, decision.threshold, decision.unit) == (3, 3, "count")
    assert [e.name for e in outbox.events].count("reports.automated_decision.applied") == 1


def test_a_repeated_report_on_one_invitation_returns_the_case_and_counts_nothing() -> None:
    cases, decisions, outbox = SpamCases(), FakeDecisions(), FakeOutbox()
    cases.count = 5
    first = _run(cases, FakeDecisions(), FakeOutbox())
    cases.existing = cases.added and _case_record(cases.added[0][0])

    stored = _run(cases, decisions, outbox)

    assert (first.status_code, stored.status_code) == (201, 200)
    assert decisions.rows == {} and outbox.events == []


def test_a_missing_invitation_and_the_senders_own_one_are_refused() -> None:
    cases = SpamCases()
    use_case = CreateInvitationSpamReportUseCase(
        cases,  # type: ignore[arg-type]
        FakeNumbers(),  # type: ignore[arg-type]
        FakeDecisions(),  # type: ignore[arg-type]
        {"invitation": FakeReader(None)},  # type: ignore[dict-item]
        FakeMedia(),  # type: ignore[arg-type]
        FakeOutbox(),  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        FakeUow(),
        clock=lambda: NOW,
    )
    with pytest.raises(ReportTargetNotFoundError):
        asyncio.run(use_case.execute(REPORTER, uuid4(), FakeCompletion()))  # type: ignore[arg-type]
    with pytest.raises(CannotReportOwnContentError):
        _run(cases, FakeDecisions(), FakeOutbox(), reporter=OWNER)
