"""Reports case statuses as request states (Decision R6; reports.md §3; requests.md §3). A value
outside these mappings gives None: the caller logs it and ignores the event (R7)."""

from app.modules.requests.domain.enums import RequestType, StatusDetail

D = StatusDetail

PROJECTED_KINDS = {"report": RequestType.REPORT, "appeal": RequestType.APPEAL}
# Cases that never become a request: no reporter account, or not the user's own matter (R2).
IGNORED_KINDS = frozenset({"guest_complaint", "event_review", "staff_report"})

_REPORT = {
    "received": D.RECEIVED,
    "triaged": D.IN_REVIEW,
    "decided": D.IN_REVIEW,
    "answered": D.ANSWERED,
    "appealed": D.APPEALED,
    "closed": D.CLOSED,
}
_APPEAL_OPEN = {"received": D.UNDER_REVIEW, "triaged": D.UNDER_REVIEW, "decided": D.UNDER_REVIEW}
_APPEAL_ENDED = frozenset({"answered", "closed"})
_APPEAL_OUTCOME = {"upheld": D.UPHELD, "rejected": D.REJECTED, "resolved": D.RESOLVED}


def case_detail(
    request_type: RequestType, status: str, appeal_outcome: str | None
) -> StatusDetail | None:
    """Reports `received` → received; `triaged`, `decided` → in_review; `answered`, `appealed`,
    `closed` as is. Appeals: open statuses → under_review; `answered` or `closed` → the
    `appeal_outcome` (upheld, rejected, resolved)."""
    if request_type is RequestType.REPORT:
        return _REPORT.get(status)
    if status in _APPEAL_OPEN:
        return _APPEAL_OPEN[status]
    if status in _APPEAL_ENDED and appeal_outcome is not None:
        return _APPEAL_OUTCOME.get(appeal_outcome)
    return None
