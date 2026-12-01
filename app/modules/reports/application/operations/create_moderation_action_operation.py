from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from app.common.events.outbox import EventOutbox
from app.modules.reports.domain.entities import ModerationActionRecord, NewModerationAction
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    LiftReason,
    RestrictionKind,
    Severity,
    TargetType,
)
from app.modules.reports.domain.events import (
    moderation_action_applied_event,
    moderation_action_reverted_event,
)
from app.modules.reports.domain.exceptions import (
    AdminReportActionAlreadyRevertedError,
    AdminReportActionNotRevertibleError,
    AdminReportCaseRequiredError,
    AdminReportTargetTypeMismatchError,
    ReportCaseNotFoundError,
    ReportDecisionNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import ModerationActionRepository
from app.modules.reports.domain.rules.moderation_actions import (
    NOT_REVERTIBLE,
    action_times,
    validate_action,
)


@dataclass(frozen=True)
class CreateActionCommand:
    """One moderation action from a staff or system path (reports-design.md "Moderation
    actions and clocks"). `duration_days` is the length of a restriction or suspension;
    `restore` names the action it reverts and takes the target from it."""

    action_type: ActionType
    actor_kind: ActorKind
    target_type: TargetType | None = None
    target_id: UUID | None = None
    subject_user_id: UUID | None = None
    case_id: UUID | None = None
    group_id: UUID | None = None
    actor_staff_id: UUID | None = None
    restriction_kind: RestrictionKind | None = None
    duration_days: int | None = None
    rule_code: str | None = None
    reason: str | None = None
    severity: Severity | None = None
    is_interim: bool = False
    is_suspected_minor: bool = False
    expected_target_state: str | None = None
    review_round: int | None = None
    restore_reason: LiftReason | None = None
    reverts_action_id: UUID | None = None
    automated_decision_id: UUID | None = None
    evidence_ref: str | None = None
    authority_order_ref: str | None = None
    police_report_ref: str | None = None


@dataclass(frozen=True)
class CreatedAction:
    action: NewModerationAction
    # False for a scheduled ban: the dispatch job emits `applied` when it starts.
    effect_emitted: bool


async def create_moderation_action(
    command: CreateActionCommand,
    *,
    actions: ModerationActionRepository,
    outbox: EventOutbox,
    now: datetime,
) -> CreatedAction:
    """Validate and insert one action and emit its effect (BRQ-13 S2, A5-A7, A10, R6; D-34).

    The only code that inserts `moderation_action` rows. Order: field rules, case lock, the
    reverted action lock (for `restore`), insert, `reports.moderation_action.applied` (or
    `reverted` for a restore, nothing for a lifted automated decision, whose own event the
    automated-decision operation emits). A non-S1 permanent ban starts after its cooling period:
    no `applied` now, the dispatch job emits it. It never commits; the caller owns the
    transaction and passes one clock reading `now`.
    """
    reverted: ModerationActionRecord | None = None
    target_type, target_id = command.target_type, command.target_id
    subject_user_id = command.subject_user_id
    if command.action_type is ActionType.RESTORE:
        reverted = await _lock_reverted(command, actions)
        target_type, target_id = reverted.target_type, reverted.target_id
        subject_user_id = reverted.subject_user_id
    if target_type is None or target_id is None:
        raise AdminReportTargetTypeMismatchError
    validate_action(
        action_type=command.action_type,
        target_type=target_type,
        restriction_kind=command.restriction_kind,
        duration_days=command.duration_days,
        rule_code=command.rule_code,
        reason=command.reason,
        is_suspected_minor=command.is_suspected_minor,
    )
    if command.case_id is None and command.group_id is None and not command.authority_order_ref:
        raise AdminReportCaseRequiredError
    if command.case_id is not None and not await actions.case_exists(command.case_id):
        raise ReportCaseNotFoundError

    times = action_times(
        action_type=command.action_type,
        duration_days=command.duration_days,
        severity=command.severity,
        is_suspected_minor=command.is_suspected_minor,
        has_subject=subject_user_id is not None,
        now=now,
    )
    starts_now = times.starts_at <= now
    emits_applied = starts_now and command.action_type not in {
        ActionType.RESTORE,
        ActionType.LIFT_AUTOMATED_DECISION,
    }
    action = NewModerationAction(
        id=uuid4(),
        case_id=command.case_id,
        group_id=command.group_id,
        actor_kind=command.actor_kind,
        actor_staff_id=command.actor_staff_id,
        action_type=command.action_type,
        restriction_kind=command.restriction_kind,
        target_type=target_type,
        target_id=target_id,
        subject_user_id=subject_user_id,
        rule_code=command.rule_code,
        reason=command.reason,
        severity=command.severity,
        is_interim=command.is_interim,
        is_suspected_minor=command.is_suspected_minor,
        expected_target_state=command.expected_target_state,
        review_round=command.review_round,
        restore_reason=_restore_reason(command),
        age_check_due_at=times.age_check_due_at,
        starts_at=times.starts_at,
        ends_at=times.ends_at,
        appeal_until=times.appeal_until,
        reverts_action_id=command.reverts_action_id,
        automated_decision_id=command.automated_decision_id,
        evidence_ref=command.evidence_ref,
        authority_order_ref=command.authority_order_ref,
        police_report_ref=command.police_report_ref,
        created_at=now,
        applied_emitted_at=now if emits_applied else None,
    )
    await actions.add(action)
    if reverted is not None:
        await outbox.emit(
            moderation_action_reverted_event(
                action,
                reverted,
                lift_reason=action.restore_reason or LiftReason.MODERATOR_LIFTED,
                occurred_at=now,
            )
        )
    elif emits_applied:
        await outbox.emit(moderation_action_applied_event(action, occurred_at=now))
    return CreatedAction(action, effect_emitted=emits_applied or reverted is not None)


def _restore_reason(command: CreateActionCommand) -> LiftReason | None:
    if command.action_type not in {ActionType.RESTORE, ActionType.LIFT_AUTOMATED_DECISION}:
        return None
    return command.restore_reason or LiftReason.MODERATOR_LIFTED


async def _lock_reverted(
    command: CreateActionCommand, actions: ModerationActionRepository
) -> ModerationActionRecord:
    if command.reverts_action_id is None:
        raise ReportDecisionNotFoundError
    reverted = await actions.lock_action(command.reverts_action_id)
    if reverted is None:
        raise ReportDecisionNotFoundError
    if reverted.action_type in NOT_REVERTIBLE:
        raise AdminReportActionNotRevertibleError
    if reverted.is_reverted:
        raise AdminReportActionAlreadyRevertedError
    return reverted
