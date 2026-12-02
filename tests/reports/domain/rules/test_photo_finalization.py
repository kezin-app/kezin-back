from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.modules.reports.domain.entities import FinalizationState
from app.modules.reports.domain.enums import ActionType, ActorKind, TargetType
from app.modules.reports.domain.rules.photo_finalization import can_finalize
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
