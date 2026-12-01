"""What a reporter sees of a case (reports.md §2.1 reporter-visible status; BRQ-11 S2, A8, AC5).

Pure functions: the use case reads the clock once and passes `now`.
"""

from collections.abc import Sequence
from datetime import datetime

from app.modules.reports.domain.enums import CaseKind, CaseStatus

_IN_REVIEW = "in_review"
# Kinds a caller can open in `reports_get_case`: their own report, appeal or guest complaint.
# `event_review` and `staff_report` cases have no reporter reply and are never shown.
REPORTER_VISIBLE_KINDS = (CaseKind.REPORT, CaseKind.APPEAL)
# Kinds whose reply can be appealed (an appeal of an appeal is not offered, doc 14 §11).
APPEALABLE_KINDS = frozenset({CaseKind.REPORT, CaseKind.GUEST_COMPLAINT})


def reporter_visible_status(status: CaseStatus) -> str:
    """`triaged` and `decided` are shown as `in_review`; the others show as they are."""
    if status in (CaseStatus.TRIAGED, CaseStatus.DECIDED):
        return _IN_REVIEW
    return status.value


def visible_timeline(
    history: Sequence[tuple[CaseStatus, datetime]],
) -> list[tuple[str, datetime]]:
    """The status timeline in order; internal steps that look the same to the reporter
    (`triaged` then `decided`) show once, at their first time."""
    timeline: list[tuple[str, datetime]] = []
    for status, occurred_at in sorted(history, key=lambda entry: entry[1]):
        visible = reporter_visible_status(status)
        if timeline and timeline[-1][0] == visible:
            continue
        timeline.append((visible, occurred_at))
    return timeline


def can_appeal(
    *,
    kind: CaseKind,
    status: CaseStatus,
    appeal_until: datetime | None,
    has_appeal: bool,
    now: datetime,
) -> bool:
    """The reply is open to an appeal while the 14-day window runs and none was filed (S2 step 3)."""
    return (
        kind in APPEALABLE_KINDS
        and status is CaseStatus.ANSWERED
        and appeal_until is not None
        and now < appeal_until
        and not has_appeal
    )
