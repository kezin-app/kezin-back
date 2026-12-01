import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.modules.reports.application.operations.record_automated_decision_operation import (
    record_automated_decision,
)
from app.modules.reports.application.use_cases.expire_automated_decisions import (
    ExpireAutomatedDecisionsUseCase,
)
from app.modules.reports.domain.enums import AutomatedDecisionType
from app.modules.reports.domain.rules.automated_decisions import new_decision
from tests.reports.application.fakes import (
    FakeClosing,
    FakeDecisions,
    FakeOutbox,
    FakeRetainMedia,
    FakeSession,
)

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def _cooldown(decisions: FakeDecisions, user=None):  # type: ignore[no-untyped-def]
    decision = new_decision(
        decision_id=uuid4(),
        user_id=user or uuid4(),
        decision_type=AutomatedDecisionType.INVITATION_COOLDOWN,
        source_module="reports",
        subject_type=None,
        subject_id=None,
        metric_name="invitation_spam_reports_30d",
        metric_value=3,
        threshold=3,
        unit="count",
        applied_at=T0,
        now=T0,
    )
    asyncio.run(record_automated_decision(decision, decisions=decisions, outbox=FakeOutbox()))  # type: ignore[arg-type]
    return decision


def _run(decisions: FakeDecisions, now: datetime, outbox: FakeOutbox | None = None):
    outbox = outbox or FakeOutbox()
    result = asyncio.run(
        ExpireAutomatedDecisionsUseCase(
            decisions,  # type: ignore[arg-type]
            FakeClosing(),  # type: ignore[arg-type]
            FakeRetainMedia(),  # type: ignore[arg-type]
            outbox,  # type: ignore[arg-type]
            FakeSession(),  # type: ignore[arg-type]
            clock=lambda: now,
        ).execute()
    )
    return result, outbox


def test_a_cooldown_past_its_end_is_lifted_with_expired_once() -> None:
    decisions = FakeDecisions()
    decision = _cooldown(decisions)

    early, early_outbox = _run(decisions, T0 + timedelta(days=29))
    result, outbox = _run(decisions, T0 + timedelta(days=30))
    again, again_outbox = _run(decisions, T0 + timedelta(days=31))

    assert early.lifted == 0 and early_outbox.events == []
    assert result.lifted == 1 and again.lifted == 0 and again_outbox.events == []
    (event,) = outbox.events
    assert event.name == "reports.automated_decision.lifted"
    assert event.payload["automated_decision_id"] == decision.id
    assert event.payload["lift_reason"] == "expired"
    assert decisions.rows[decision.id].status.value == "lifted"


def test_a_decision_without_an_end_is_never_expired() -> None:
    decisions = FakeDecisions()
    asyncio.run(
        record_automated_decision(
            new_decision(
                decision_id=uuid4(),
                user_id=uuid4(),
                decision_type=AutomatedDecisionType.APPROVAL_ONLY_JOINING,
                source_module="participations",
                subject_type="event",
                subject_id=uuid4(),
                metric_name="attendance_last_10_confirmed",
                metric_value=40,
                threshold=50,
                unit="percent",
                applied_at=T0,
                now=T0,
            ),
            decisions=decisions,  # type: ignore[arg-type]
            outbox=FakeOutbox(),  # type: ignore[arg-type]
        )
    )

    result, _ = _run(decisions, T0 + timedelta(days=400))

    assert result.lifted == 0


def test_one_failing_decision_does_not_stop_the_others() -> None:
    decisions = FakeDecisions()
    bad, good = _cooldown(decisions), _cooldown(decisions)
    decisions.failing.add(bad.id)

    result, outbox = _run(decisions, T0 + timedelta(days=31))

    assert (result.lifted, result.failed) == (1, 1)
    assert [e.payload["automated_decision_id"] for e in outbox.events] == [good.id]
