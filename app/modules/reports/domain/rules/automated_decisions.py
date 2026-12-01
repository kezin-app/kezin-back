"""Rules of automated decisions (reports.md §2.8; BRQ-11 S4, R7, A10; BRQ-07 A6, R5; AD-17)."""

from datetime import datetime, timedelta
from uuid import UUID

from app.modules.reports.domain.entities import NewAutomatedDecision
from app.modules.reports.domain.enums import AutomatedDecisionType

INVITATION_COOLDOWN = timedelta(days=30)
# The invitation cooldown is decided by reports from three R11 cases in 30 days (BRQ-07 R5).
INVITATION_SPAM_THRESHOLD = 3
INVITATION_SPAM_WINDOW = timedelta(days=30)


def decision_ends_at(decision_type: AutomatedDecisionType, applied_at: datetime) -> datetime | None:
    """Set by reports only (AD-17): 30 days for the invitation cooldown; the others end by
    metric recovery, appeal or a moderator."""
    if decision_type is AutomatedDecisionType.INVITATION_COOLDOWN:
        return applied_at + INVITATION_COOLDOWN
    return None


def new_decision(
    *,
    decision_id: UUID,
    user_id: UUID,
    decision_type: AutomatedDecisionType,
    source_module: str,
    subject_type: str | None,
    subject_id: UUID | None,
    metric_name: str,
    metric_value: int,
    threshold: int,
    unit: str,
    applied_at: datetime,
    now: datetime,
    subject_snapshot_id: UUID | None = None,
    source_outbox_id: UUID | None = None,
    metric_numerator: int | None = None,
    metric_denominator: int | None = None,
) -> NewAutomatedDecision:
    return NewAutomatedDecision(
        id=decision_id,
        user_id=user_id,
        decision_type=decision_type,
        source_module=source_module,
        source_outbox_id=source_outbox_id,
        subject_type=subject_type,
        subject_id=subject_id,
        subject_snapshot_id=subject_snapshot_id,
        metric_name=metric_name,
        metric_value=metric_value,
        metric_numerator=metric_numerator,
        metric_denominator=metric_denominator,
        threshold=threshold,
        unit=unit,
        applied_at=applied_at,
        ends_at=decision_ends_at(decision_type, applied_at),
        created_at=now,
    )
