"""Derived status of a decision for its subject (reports.md §2.7 `ReportDecisionStatus`)."""

from datetime import datetime
from enum import StrEnum


class DecisionStatus(StrEnum):
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    ENDED = "ended"
    REVERTED = "reverted"


def decision_status(
    *,
    is_reverted: bool,
    starts_at: datetime,
    ends_at: datetime | None,
    ended_emitted: bool,
    finalized: bool,
    now: datetime,
) -> DecisionStatus:
    """`reverted` when a restore row references it; `scheduled` while it waits for `starts_at`;
    `ended` when the duration elapsed or a one-off effect is final; otherwise `active`."""
    if is_reverted:
        return DecisionStatus.REVERTED
    if starts_at > now:
        return DecisionStatus.SCHEDULED
    if ended_emitted or finalized or (ends_at is not None and ends_at <= now):
        return DecisionStatus.ENDED
    return DecisionStatus.ACTIVE


def appeal_open(
    *, appeal_until: datetime | None, is_reverted: bool, has_appeal: bool, now: datetime
) -> bool:
    """The notice can be appealed for 14 days, once, while the decision stands."""
    return appeal_until is not None and now < appeal_until and not is_reverted and not has_appeal
