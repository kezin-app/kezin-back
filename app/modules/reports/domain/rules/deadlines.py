"""Case deadlines (reports.md §2.1; reports-design.md "Case rules"; BRQ-11 R3; BRQ-13 R1).

Pure functions: the caller reads the clock once and passes `created_at`. `review_due_at` needs
the working-day calendar and is computed by the use case that owns the appeal.
"""

from datetime import datetime, timedelta

from app.modules.reports.domain.enums import CaseKind, Severity

LEGAL_DEADLINE = timedelta(days=20)
APPEAL_WINDOW = timedelta(days=14)
APPEAL_TARGET = timedelta(days=10)
APPEAL_REVIEW_WORKING_DAYS = 3
APPEAL_TARGET_WORKING_DAYS = 2
ALERT_SHARE_PERCENT = 80
# A review case opened by a stop-word hide: a moderator decides within 24 h (BRQ-04 S5 step 3).
EVENT_AUTO_HIDE_REVIEW_TARGET = timedelta(hours=24)

_TRIAGE = {
    Severity.S1: timedelta(hours=4),
    Severity.S2: timedelta(hours=24),
}
_TRIAGE_DEFAULT = timedelta(hours=48)
_TARGET = {
    Severity.S1: timedelta(days=5),
    Severity.S2: timedelta(days=5),
}
_TARGET_DEFAULT = timedelta(days=10)


def due_at(received_at: datetime) -> datetime:
    """The legal deadline: 20 calendar days; never updated afterwards."""
    return received_at + LEGAL_DEADLINE


def triage_due_at(created_at: datetime, severity: Severity | None) -> datetime:
    return created_at + (_TRIAGE.get(severity, _TRIAGE_DEFAULT) if severity else _TRIAGE_DEFAULT)


def target_due_at(created_at: datetime, severity: Severity | None) -> datetime:
    return created_at + (_TARGET.get(severity, _TARGET_DEFAULT) if severity else _TARGET_DEFAULT)


def appeal_target_due_at(created_at: datetime) -> datetime:
    return created_at + APPEAL_TARGET


def appeal_until(replied_at: datetime) -> datetime:
    return replied_at + APPEAL_WINDOW


def deadline_alert_at(received_at: datetime) -> datetime:
    """When 80 % of the legal deadline has passed."""
    return received_at + LEGAL_DEADLINE * ALERT_SHARE_PERCENT // 100


def triage_target_due_at(
    kind: CaseKind, severity: Severity, created_at: datetime
) -> datetime | None:
    """The new target deadline after triage; None keeps the stored one (appeals have a fixed
    10-day target and an event review copies the deadline events computed)."""
    if kind in {CaseKind.APPEAL, CaseKind.EVENT_REVIEW}:
        return None
    return target_due_at(created_at, severity)
