"""Request rules of `admin_reports_create_action` that the schema cannot express
(reports.admin.yaml `AdminReportActionCreateRequest`; BRQ-13 S2, A10; AD-17; adversary F8).

Pure functions; the type, rule and duration rules shared with the system paths live in
`moderation_actions.py`.
"""

from uuid import UUID

from app.modules.reports.domain.enums import ActionType, CaseKind, LiftReason, TargetType
from app.modules.reports.domain.exceptions import (
    AdminReportCaseRequiredError,
    AdminReportFieldInvalidError,
    AdminReportTargetStateConflictError,
    AdminReportTargetTypeMismatchError,
)

A = ActionType

REVERSAL_ACTIONS = frozenset({A.RESTORE, A.LIFT_AUTOMATED_DECISION})
# A moderator answers an upheld appeal or lifts on their own; `expired` and
# `metric_recovered` belong to the system (AD-17).
STAFF_RESTORE_REASONS = frozenset({LiftReason.APPEAL_UPHELD, LiftReason.MODERATOR_LIFTED})
REVIEW_ACTIONS = frozenset({A.APPROVE_EVENT, A.DECLINE_EVENT})


def validate_admin_action_fields(
    *,
    action_type: ActionType,
    target_type: TargetType,
    restore_reason: LiftReason | None,
    reverts_action_id: UUID | None,
    automated_decision_id: UUID | None,
    expected_target_state: str | None,
    review_round: int | None,
) -> None:
    """Raise VALIDATION_FAILED naming the first field a staff action is missing or misuses."""
    if restore_reason is not None and (
        action_type not in REVERSAL_ACTIONS or restore_reason not in STAFF_RESTORE_REASONS
    ):
        raise AdminReportFieldInvalidError("restore_reason")
    if action_type is A.RESTORE and reverts_action_id is None:
        raise AdminReportFieldInvalidError("reverts_action_id")
    if action_type is A.LIFT_AUTOMATED_DECISION and automated_decision_id is None:
        raise AdminReportFieldInvalidError("automated_decision_id")
    if (
        target_type is TargetType.EVENT
        and action_type not in REVERSAL_ACTIONS
        and expected_target_state is None
    ):
        raise AdminReportFieldInvalidError("expected_target_state")
    if action_type in REVIEW_ACTIONS and review_round is None:
        raise AdminReportFieldInvalidError("review_round")


def check_review_round(
    *,
    action_type: ActionType,
    case_kind: CaseKind | None,
    case_review_round: int | None,
    review_round: int | None,
) -> None:
    """Approve and decline answer an `event_review` case in the round the moderator saw; a later
    round means the event was resubmitted meanwhile (409)."""
    if action_type not in REVIEW_ACTIONS:
        return
    if case_kind is None:
        raise AdminReportCaseRequiredError
    if case_kind is not CaseKind.EVENT_REVIEW:
        raise AdminReportTargetTypeMismatchError
    if case_review_round != review_round:
        raise AdminReportTargetStateConflictError
