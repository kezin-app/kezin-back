import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.common.contracts.automated_decisions import AutomatedDecisionNotActive
from app.modules.reports.application.operations.record_automated_decision_operation import (
    record_automated_decision,
)
from app.modules.reports.application.use_cases.lift_automated_decision import (
    LiftAutomatedDecisionUseCase,
)
from app.modules.reports.domain.entities import CaseToClose
from app.modules.reports.domain.enums import (
    AppealOutcome,
    AutomatedDecisionType,
    CaseKind,
    CaseStatus,
    CloseReason,
    LiftReason,
)
from app.modules.reports.domain.rules.automated_decisions import new_decision
from tests.reports.application.fakes import (
    FakeClosing,
    FakeDecisions,
    FakeOutbox,
    FakeRetainMedia,
    FakeSession,
)

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
USER = uuid4()
EVENT = uuid4()


def _decision(
    decision_type: AutomatedDecisionType = AutomatedDecisionType.APPROVAL_ONLY_JOINING, **changes
):  # type: ignore[no-untyped-def]
    values = {
        "user_id": USER,
        "decision_type": decision_type,
        "source_module": "participations",
        "subject_type": "event",
        "subject_id": EVENT,
        "metric_name": "attendance_last_10_confirmed",
        "metric_value": 40,
        "threshold": 50,
        "unit": "percent",
        "applied_at": NOW,
        "now": NOW,
    }
    values.update(changes)
    return new_decision(decision_id=uuid4(), **values)


def _appeal(status: CaseStatus = CaseStatus.RECEIVED) -> CaseToClose:
    return CaseToClose(
        id=uuid4(),
        case_number="KZ-2026-000009",
        kind=CaseKind.APPEAL,
        status=status,
        severity=None,
        reporter_user_id=USER,
        reporter_email=None,
        outcome=None,
        appeal_outcome=None,
        appeal_until=None,
        has_permanent_ban=False,
        retained_media_ids=(),
    )


def test_a_recorded_decision_emits_applied_with_the_metric_and_no_end() -> None:
    decisions, outbox = FakeDecisions(), FakeOutbox()

    decision_id, created = asyncio.run(
        record_automated_decision(_decision(), decisions=decisions, outbox=outbox)  # type: ignore[arg-type]
    )

    assert created is True and decisions.adds == 1
    (event,) = outbox.events
    assert (event.name, event.version, event.aggregate_id) == (
        "reports.automated_decision.applied",
        1,
        decision_id,
    )
    assert event.payload["metric_name"] == "attendance_last_10_confirmed"
    assert (event.payload["metric_value"], event.payload["threshold"]) == (40, 50)
    assert event.payload["ends_at"] is None and event.payload["unit"] == "percent"


def test_the_invitation_cooldown_ends_after_30_days() -> None:
    decision = _decision(
        AutomatedDecisionType.INVITATION_COOLDOWN,
        subject_type=None,
        subject_id=None,
        metric_name="invitation_spam_reports_30d",
        metric_value=3,
        threshold=3,
        unit="count",
    )

    assert decision.ends_at == NOW + timedelta(days=30)


def test_a_second_decision_of_the_same_user_and_type_returns_the_first_with_no_event() -> None:
    decisions, outbox = FakeDecisions(), FakeOutbox()
    first, _ = asyncio.run(
        record_automated_decision(_decision(), decisions=decisions, outbox=outbox)  # type: ignore[arg-type]
    )

    second, created = asyncio.run(
        record_automated_decision(_decision(metric_value=30), decisions=decisions, outbox=outbox)  # type: ignore[arg-type]
    )

    assert second == first and created is False
    assert decisions.adds == 1 and len(outbox.events) == 1


def _lift(decisions, closing, outbox, decision_id, reason):  # type: ignore[no-untyped-def]
    return asyncio.run(
        LiftAutomatedDecisionUseCase(
            decisions,
            closing,
            FakeRetainMedia(),  # type: ignore[arg-type]
            outbox,
            FakeSession(),  # type: ignore[arg-type]
        ).execute(decision_id, reason, NOW + timedelta(days=2))
    )


def _applied() -> tuple[FakeDecisions, FakeClosing, FakeOutbox, object]:
    decisions, outbox = FakeDecisions(), FakeOutbox()
    decision_id, _ = asyncio.run(
        record_automated_decision(_decision(), decisions=decisions, outbox=outbox)  # type: ignore[arg-type]
    )
    outbox.events.clear()
    return decisions, FakeClosing(), outbox, decision_id


def test_a_recovered_metric_lifts_the_decision_and_emits_lifted() -> None:
    decisions, closing, outbox, decision_id = _applied()

    _lift(decisions, closing, outbox, decision_id, LiftReason.METRIC_RECOVERED)

    row = decisions.rows[decision_id]  # type: ignore[index]
    assert row.status.value == "lifted" and row.lift_reason == "metric_recovered"
    (event,) = outbox.events
    assert (event.name, event.version) == ("reports.automated_decision.lifted", 2)
    assert event.payload["lift_reason"] == "metric_recovered" and event.payload["user_id"] == USER
    assert closing.closed == []


def test_a_decision_lifted_twice_raises_not_active_the_second_time() -> None:
    decisions, closing, outbox, decision_id = _applied()
    _lift(decisions, closing, outbox, decision_id, LiftReason.EXPIRED)

    with pytest.raises(AutomatedDecisionNotActive):
        _lift(decisions, closing, outbox, decision_id, LiftReason.METRIC_RECOVERED)
    with pytest.raises(AutomatedDecisionNotActive):
        _lift(decisions, closing, outbox, uuid4(), LiftReason.EXPIRED)
    assert len(outbox.events) == 1


@pytest.mark.parametrize("reason", [LiftReason.METRIC_RECOVERED, LiftReason.EXPIRED])
def test_recovery_and_expiry_close_an_open_appeal_as_resolved(reason: LiftReason) -> None:
    decisions, closing, outbox, decision_id = _applied()
    appeal = _appeal()
    decisions.appeal = (appeal.id, CaseStatus.RECEIVED, None)
    closing.cases[appeal.id] = appeal

    _lift(decisions, closing, outbox, decision_id, reason)

    ((closed_id, close_reason, _, outcome),) = closing.closed
    assert closed_id == appeal.id
    assert (close_reason, outcome) == (CloseReason.RESOLVED_AUTOMATICALLY, AppealOutcome.RESOLVED)
    assert [e.name for e in outbox.events] == [
        "reports.automated_decision.lifted",
        "reports.case.status_changed",
    ]
    assert outbox.events[1].payload["appeal_outcome"] == "resolved"
    assert outbox.events[1].payload["notify_subject_user_id"] == USER


@pytest.mark.parametrize("reason", [LiftReason.APPEAL_UPHELD, LiftReason.MODERATOR_LIFTED])
def test_a_moderator_lift_leaves_the_appeal_to_the_moderator(reason: LiftReason) -> None:
    decisions, closing, outbox, decision_id = _applied()
    appeal = _appeal()
    decisions.appeal = (appeal.id, CaseStatus.RECEIVED, None)
    closing.cases[appeal.id] = appeal

    _lift(decisions, closing, outbox, decision_id, reason)

    assert closing.closed == []
    assert [e.name for e in outbox.events] == ["reports.automated_decision.lifted"]
