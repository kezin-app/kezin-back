from typing import Any

from app.modules.reports.domain.entities import OpenedCase


def case_created_body(opened: OpenedCase) -> dict[str, Any]:
    """The JSON of `ReportCaseCreatedResponse`, stored as the idempotent response."""
    case = opened.case
    return {
        "case_id": str(case.id),
        "case_number": case.case_number,
        "kind": case.kind.value,
        "status": reporter_visible_status(case.status.value),
        "created_at": case.created_at.isoformat(),
        "due_at": case.due_at.isoformat(),
        "review_due_at": None if case.review_due_at is None else case.review_due_at.isoformat(),
        "is_existing": opened.is_existing,
    }


def reporter_visible_status(status: str) -> str:
    """`triaged` and `decided` are shown as `in_review` (reports.md §2.1)."""
    return "in_review" if status in {"triaged", "decided"} else status
