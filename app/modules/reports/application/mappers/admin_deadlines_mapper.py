from datetime import datetime

from app.modules.reports.application.dto import AdminDeadlinesDto


def admin_deadlines(
    *,
    created_at: datetime,
    legal_due_at: datetime,
    target_due_at: datetime | None,
    triage_due_at: datetime | None,
    deadline_alerted_at: datetime | None,
    overdue_at: datetime | None,
    now: datetime,
) -> AdminDeadlinesDto:
    """`AdminReportDeadlines`: an open case is overdue once its legal deadline has passed."""
    return AdminDeadlinesDto(
        created_at=created_at,
        legal_due_at=legal_due_at,
        target_due_at=target_due_at,
        triage_due_at=triage_due_at,
        deadline_alerted_at=deadline_alerted_at,
        overdue_at=overdue_at,
        is_overdue=overdue_at is not None or legal_due_at < now,
    )
