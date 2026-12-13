from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.reports.domain.entities import FinalizationState, TargetHide
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    AppealOutcome,
    CaseKind,
    CaseOutcome,
    CaseStatus,
    TargetType,
)
from app.modules.reports.domain.rules.photo_finalization import can_finalize, hides_to_lift
from tests.reports.application.fakes import record_of

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def _state(**changes: object) -> FinalizationState:
    from app.modules.reports.domain.entities import NewModerationAction

    action = NewModerationAction(
        id=uuid4(),
        case_id=uuid4(),
        group_id=None,
        actor_kind=ActorKind.SYSTEM,
        actor_staff_id=None,
        action_type=ActionType.HIDE_PROFILE_PHOTO,
        restriction_kind=None,
        target_type=TargetType.AVATAR,
        target_id=uuid4(),
        subject_user_id=uuid4(),
        rule_code="R13",
        reason="r",
        severity=None,
        is_interim=False,
        is_suspected_minor=False,
        expected_target_state=None,
        review_round=None,
        restore_reason=None,
        age_check_due_at=None,
        starts_at=NOW - timedelta(days=15),
        ends_at=None,
        appeal_until=NOW - timedelta(minutes=1),
        reverts_action_id=None,
        automated_decision_id=None,
        evidence_ref=None,
        authority_order_ref=None,
        police_report_ref=None,
        created_at=NOW - timedelta(days=15),
        applied_emitted_at=NOW - timedelta(days=15),
    )
    values: dict[str, object] = {
        "action": record_of(action),
        "finalized": False,
        "is_system_hide": True,
        "has_pending_appeal": False,
        "case_decided": True,
        "case_due_at": NOW + timedelta(days=5),
        "claim_unfounded": False,
        "target_hide_finalized": False,
    }
    values.update(changes)
    return FinalizationState(**values)  # type: ignore[arg-type]


def test_a_decided_hide_is_final_after_its_window() -> None:
    assert can_finalize(_state(), NOW) is True


def test_an_undecided_system_hide_waits_for_the_decision_or_the_deadline() -> None:
    open_case = _state(case_decided=False)
    late = _state(case_decided=False, case_due_at=NOW - timedelta(seconds=1))

    assert can_finalize(open_case, NOW) is False
    assert can_finalize(late, NOW) is True


def test_a_staff_hide_needs_only_the_window() -> None:
    assert can_finalize(_state(is_system_hide=False, case_decided=False), NOW) is True


def test_nothing_is_final_inside_the_window_with_an_appeal_or_once_reverted_or_finalized() -> None:
    state = _state()
    inside = replace(state.action, appeal_until=NOW + timedelta(hours=1))

    assert can_finalize(replace(state, action=inside), NOW) is False
    assert can_finalize(replace(state, has_pending_appeal=True), NOW) is False
    assert (
        can_finalize(replace(state, action=replace(state.action, is_reverted=True)), NOW) is False
    )
    assert can_finalize(replace(state, finalized=True), NOW) is False
    assert (
        can_finalize(replace(state, action=replace(state.action, appeal_until=None)), NOW) is False
    )


def test_the_hide_of_an_unfounded_claim_is_final_only_with_another_hide_of_the_image() -> None:
    kept = _state(claim_unfounded=True, case_due_at=NOW - timedelta(days=1))

    assert can_finalize(kept, NOW) is False
    assert can_finalize(replace(kept, target_hide_finalized=True), NOW) is True
    assert can_finalize(replace(kept, is_system_hide=False), NOW) is True


def _hide(**changes: object) -> TargetHide:
    values: dict[str, object] = {
        "action": _state().action,
        "finalized": False,
        "case_kind": CaseKind.REPORT,
        "case_status": CaseStatus.ANSWERED,
        "case_outcome": CaseOutcome.NO_VIOLATION_FOUND,
        "case_appeal_outcome": None,
    }
    values.update(changes)
    return TargetHide(**values)  # type: ignore[arg-type]


def test_every_standing_automatic_hide_of_unfounded_claims_is_lifted() -> None:
    first, second = _hide(), _hide(case_status=CaseStatus.CLOSED)
    reverted = _hide(action=replace(_state().action, is_reverted=True))

    assert hides_to_lift([first, reverted, second]) == [first, second]
    assert hides_to_lift([reverted]) == []


@pytest.mark.parametrize(
    "other",
    [
        {"case_status": CaseStatus.RECEIVED, "case_outcome": None},
        {"case_status": CaseStatus.TRIAGED, "case_outcome": None},
        {"case_status": CaseStatus.DECIDED, "case_outcome": None},
        {"case_outcome": CaseOutcome.ACTION_TAKEN},
        {"case_appeal_outcome": AppealOutcome.UPHELD},
        {"finalized": True},
        {"action": replace(_state().action, actor_kind=ActorKind.STAFF)},
        {"case_kind": None, "case_status": None, "case_outcome": None},
    ],
)
def test_the_image_stays_hidden_for_another_reason(other: dict[str, object]) -> None:
    assert hides_to_lift([_hide(), _hide(**other)]) == []
