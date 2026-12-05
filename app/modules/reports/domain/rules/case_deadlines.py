"""Which statutory marks a case has reached (reports.md §2.1, §7; BRQ-13 A2; NFR-11).

`deadline_alerted_at` at 80 % of the time to the deadline, `overdue_at` at 100 %, while the case
is not answered. The deadline is the legal `due_at`, or the earlier `review_due_at` of the
objection to an automated decision. Pure: the caller reads the clock once.
"""

from dataclasses import dataclass
from datetime import datetime

from app.modules.reports.domain.rules.deadlines import ALERT_SHARE_PERCENT

ALERT_ALERT_TYPE = "case_deadline_80"
OVERDUE_ALERT_TYPE = "case_overdue"


@dataclass(frozen=True)
class DeadlineMarks:
    alert: bool
    overdue: bool


def effective_deadline(due_at: datetime, review_due_at: datetime | None) -> datetime:
    return due_at if review_due_at is None else min(due_at, review_due_at)


def deadline_marks(
    *,
    received_at: datetime,
    due_at: datetime,
    review_due_at: datetime | None,
    alerted: bool,
    overdue: bool,
    now: datetime,
) -> DeadlineMarks:
    """The marks still to set at `now`: 80 % of the span from receipt, and the deadline itself."""
    deadline = effective_deadline(due_at, review_due_at)
    alert_at = received_at + (deadline - received_at) * ALERT_SHARE_PERCENT // 100
    return DeadlineMarks(
        alert=not alerted and now >= alert_at,
        overdue=not overdue and now >= deadline,
    )
