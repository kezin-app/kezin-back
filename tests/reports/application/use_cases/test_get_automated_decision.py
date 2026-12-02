import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.common.localization.service import reset_locale, set_locale
from app.modules.reports.application.operations.record_automated_decision_operation import (
    record_automated_decision,
)
from app.modules.reports.application.use_cases.get_automated_decision import (
    GetAutomatedDecisionUseCase,
)
from app.modules.reports.domain.enums import AppealOutcome, AutomatedDecisionType, CaseStatus
from app.modules.reports.domain.exceptions import ReportAutomatedDecisionNotFoundError
from app.modules.reports.domain.rules.automated_decisions import new_decision
from tests.reports.application.fakes import FakeDecisions, FakeOutbox

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
USER = uuid4()
EVENT = uuid4()


def _stored(decisions: FakeDecisions, decision_type: AutomatedDecisionType, **changes):  # type: ignore[no-untyped-def]
    values = {
        "user_id": USER,
        "decision_type": decision_type,
        "source_module": "participations",
        "subject_type": None,
        "subject_id": None,
        "metric_name": "attendance_last_10_confirmed",
        "metric_value": 40,
        "threshold": 50,
        "unit": "percent",
        "applied_at": NOW,
        "now": NOW,
    }
    values.update(changes)
    decision = new_decision(decision_id=uuid4(), **values)
    asyncio.run(record_automated_decision(decision, decisions=decisions, outbox=FakeOutbox()))  # type: ignore[arg-type]
    return decision


def _get(decisions: FakeDecisions, decision_id, locale="en", user=USER):  # type: ignore[no-untyped-def]
    token = set_locale(locale)
    try:
        return asyncio.run(GetAutomatedDecisionUseCase(decisions).execute(user, decision_id))  # type: ignore[arg-type]
    finally:
        reset_locale(token)


def test_the_reliability_restriction_shows_the_metric_against_its_threshold() -> None:
    decisions = FakeDecisions()
    decision = _stored(decisions, AutomatedDecisionType.APPROVAL_ONLY_JOINING)

    dto = _get(decisions, decision.id)

    assert dto.title == "Approval-only joining" and dto.status == "applied"
    assert dto.metric.comparison_text == "40 % < 50 %"
    assert (dto.metric.value, dto.metric.threshold, dto.metric.unit) == (40, 50, "percent")
    assert dto.how_to_lift.startswith("Lifted when attendance reaches 50 %")
    assert dto.ends_at is None and dto.subject is None
    assert dto.can_appeal is True and dto.appeal_case_id is None


def test_the_invitation_cooldown_shows_its_end_date_and_the_count() -> None:
    decisions = FakeDecisions()
    decision = _stored(
        decisions,
        AutomatedDecisionType.INVITATION_COOLDOWN,
        metric_name="invitation_spam_reports_30d",
        metric_value=3,
        threshold=3,
        unit="count",
    )

    dto = _get(decisions, decision.id)

    assert dto.metric.comparison_text == "3 of 3 reports in 30 days"
    assert dto.how_to_lift == f"Lifted on {(NOW + timedelta(days=30)).date().isoformat()}"


def test_the_event_auto_hide_names_the_event() -> None:
    decisions = FakeDecisions()
    decision = _stored(
        decisions,
        AutomatedDecisionType.EVENT_AUTO_HIDE,
        subject_type="event",
        subject_id=EVENT,
        metric_name="stop_word_match",
        metric_value=1,
        threshold=1,
        unit="count",
    )

    dto = _get(decisions, decision.id, locale="ru")

    assert dto.subject is not None and dto.subject.target_id == EVENT
    assert dto.title == "Событие скрыто автоматически"


def test_an_appeal_closes_can_appeal_and_shows_its_status_and_outcome() -> None:
    decisions = FakeDecisions()
    appeal_id = uuid4()
    decisions.appeal = (appeal_id, CaseStatus.TRIAGED, None)
    decision = _stored(decisions, AutomatedDecisionType.APPROVAL_ONLY_JOINING)
    in_review = _get(decisions, decision.id)
    decisions.rows[decision.id] = decisions.rows[decision.id].__class__(
        **{
            **decisions.rows[decision.id].__dict__,
            "appeal_case_status": CaseStatus.CLOSED,
            "appeal_outcome": AppealOutcome.REJECTED,
        }
    )
    closed = _get(decisions, decision.id)

    assert (in_review.can_appeal, in_review.appeal_status) == (False, "in_review")
    assert in_review.appeal_case_id == appeal_id
    assert (closed.appeal_status, closed.appeal_outcome) == ("closed", AppealOutcome.REJECTED)


def test_another_users_decision_is_not_found() -> None:
    decisions = FakeDecisions()
    decision = _stored(decisions, AutomatedDecisionType.APPROVAL_ONLY_JOINING)

    with pytest.raises(ReportAutomatedDecisionNotFoundError):
        _get(decisions, decision.id, user=uuid4())
    with pytest.raises(ReportAutomatedDecisionNotFoundError):
        _get(decisions, uuid4())
