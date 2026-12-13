"""Rules of one moderation action (reports.md §2.7; BRQ-13 S2 step 1-2, A5-A7, A10; D-34).

Pure functions: the caller reads the clock once and passes `now`.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.modules.reports.domain.enums import (
    ActionType,
    RestrictionKind,
    Severity,
    TargetType,
)
from app.modules.reports.domain.exceptions import (
    AdminReportDurationInvalidError,
    AdminReportRuleRequiredError,
    AdminReportTargetTypeMismatchError,
)

A = ActionType
T = TargetType

RESTRICT_DAYS = (7, 30)
SUSPEND_DAYS = (7, 90)
BAN_COOLING_PERIOD = timedelta(hours=24)
APPEAL_WINDOW = timedelta(days=14)
AGE_CHECK_WINDOW = timedelta(days=7)

# Target types an action type accepts (admin contract, `admin_reports_create_action`).
TARGET_TYPES_BY_ACTION: dict[ActionType, frozenset[TargetType]] = {
    A.APPROVE_EVENT: frozenset({T.EVENT}),
    A.DECLINE_EVENT: frozenset({T.EVENT}),
    A.UNPUBLISH_EVENT: frozenset({T.EVENT}),
    A.CANCEL_EVENT: frozenset({T.EVENT}),
    A.HIDE_CONTENT: frozenset({T.EVENT, T.PHOTO, T.MESSAGE}),
    A.REMOVE_CONTENT: frozenset({T.EVENT, T.PHOTO, T.MESSAGE}),
    A.HIDE_PROFILE_PHOTO: frozenset({T.AVATAR, T.COVER_PHOTO}),
    A.WARN: frozenset({T.USER}),
    A.RESTRICT: frozenset({T.USER}),
    A.SUSPEND: frozenset({T.USER}),
    A.BAN: frozenset({T.USER}),
    A.LIFT_AUTOMATED_DECISION: frozenset({T.USER, T.EVENT}),
}

# Actions that sanction the subject and so count towards repetition (BRQ-13 R5); an approval or a
# reversal is not one.
SANCTION_ACTIONS = frozenset(ActionType) - {
    A.APPROVE_EVENT,
    A.RESTORE,
    A.LIFT_AUTOMATED_DECISION,
}

# No rule and no reason: the moderator restricts nobody (D-34).
NO_RULE_ACTIONS = frozenset({A.APPROVE_EVENT, A.RESTORE})
# No subject user, so no appeal and no notice.
NO_APPEAL_ACTIONS = frozenset({A.APPROVE_EVENT, A.RESTORE})
# Actions a `restore` cannot revert: they restrict nobody or are themselves reversals.
NOT_REVERTIBLE = frozenset({A.APPROVE_EVENT, A.RESTORE, A.LIFT_AUTOMATED_DECISION, A.WARN})


@dataclass(frozen=True)
class ActionTimes:
    starts_at: datetime
    ends_at: datetime | None
    appeal_until: datetime | None
    age_check_due_at: datetime | None


def requires_rule(action_type: ActionType) -> bool:
    return action_type not in NO_RULE_ACTIONS


def validate_action(
    *,
    action_type: ActionType,
    target_type: TargetType,
    restriction_kind: RestrictionKind | None,
    duration_days: int | None,
    rule_code: str | None,
    reason: str | None,
    is_suspected_minor: bool,
) -> None:
    """Raise the contract error of the first rule a new action breaks."""
    if action_type is not A.RESTORE and target_type not in TARGET_TYPES_BY_ACTION[action_type]:
        raise AdminReportTargetTypeMismatchError
    if requires_rule(action_type) and (not rule_code or not reason or not reason.strip()):
        raise AdminReportRuleRequiredError
    _validate_duration(action_type, restriction_kind, duration_days, is_suspected_minor)


def _validate_duration(
    action_type: ActionType,
    restriction_kind: RestrictionKind | None,
    duration_days: int | None,
    is_suspected_minor: bool,
) -> None:
    if action_type is A.RESTRICT:
        if restriction_kind is None or not _within(duration_days, RESTRICT_DAYS):
            raise AdminReportDurationInvalidError
        return
    if restriction_kind is not None:
        raise AdminReportDurationInvalidError
    if action_type is A.SUSPEND and not is_suspected_minor:
        if not _within(duration_days, SUSPEND_DAYS):
            raise AdminReportDurationInvalidError
        return
    # Everything else, a suspected-minor suspension included, has no duration of its own.
    if duration_days is not None or (is_suspected_minor and action_type is not A.SUSPEND):
        raise AdminReportDurationInvalidError


def _within(days: int | None, bounds: tuple[int, int]) -> bool:
    return days is not None and bounds[0] <= days <= bounds[1]


def action_times(
    *,
    action_type: ActionType,
    duration_days: int | None,
    severity: Severity | None,
    is_suspected_minor: bool,
    has_subject: bool,
    now: datetime,
) -> ActionTimes:
    """When the action starts, ends and can be appealed.

    A non-S1 permanent ban starts after a 24 h cooling period (A5); a suspected-minor
    suspension has no end and an age check due in 7 days (A7). The notice can be appealed for
    14 days when the action has a subject.
    """
    starts_at = now
    if action_type is A.BAN and severity is not Severity.S1:
        starts_at = now + BAN_COOLING_PERIOD
    ends_at = None
    if duration_days is not None and not is_suspected_minor:
        ends_at = starts_at + timedelta(days=duration_days)
    appeal_until = (
        now + APPEAL_WINDOW if has_subject and action_type not in NO_APPEAL_ACTIONS else None
    )
    return ActionTimes(
        starts_at=starts_at,
        ends_at=ends_at,
        appeal_until=appeal_until,
        age_check_due_at=now + AGE_CHECK_WINDOW if is_suspected_minor else None,
    )
