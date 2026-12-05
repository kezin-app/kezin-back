"""Rules of a case registered by staff (`admin_reports_register_case`; BRQ-13 4.3, §5, S1 step 1;
BRQ-11 A1; BRQ-01 A15)."""

from datetime import date, datetime
from uuid import UUID

from app.modules.reports.domain.enums import CaseKind, Category, TargetType
from app.modules.reports.domain.exceptions import AdminReportFieldInvalidError
from app.modules.reports.domain.rules.report_validation import (
    validate_guest_complaint,
    validate_new_report,
)

REGISTERED_KINDS: frozenset[CaseKind] = frozenset({CaseKind.GUEST_COMPLAINT, CaseKind.STAFF_REPORT})


def registered_received_at(
    *,
    kind: CaseKind,
    reporter_email: str | None,
    received_at: datetime,
    target_type: TargetType,
    target_id: UUID | None,
    category: Category,
    now: datetime,
    today: date,
) -> datetime:
    """Validate a staff-registered case and return the moment its legal deadline counts from.

    A guest complaint keeps the guest rules (an event or Kezin itself, guest categories), needs
    the sender's e-mail and an arrival time that is not in the future; its 20 days count from
    `received_at` (Q-ADMIN-REPORTS-1). A staff report follows the app rules of a report, has no
    e-mail and counts from now whatever `received_at` says.
    """
    if kind not in REGISTERED_KINDS:
        raise AdminReportFieldInvalidError("kind")
    if kind is CaseKind.GUEST_COMPLAINT:
        if reporter_email is None:
            raise AdminReportFieldInvalidError("reporter_email")
        if received_at > now:
            raise AdminReportFieldInvalidError("received_at")
        validate_guest_complaint(
            target_type=target_type,
            has_event_id=target_id is not None,
            category=category,
            happened_offline=False,
            offline_date=None,
            today=today,
        )
        return received_at
    if reporter_email is not None:
        raise AdminReportFieldInvalidError("reporter_email")
    validate_new_report(
        target_type=target_type,
        has_target_id=target_id is not None,
        category=category,
        happened_offline=False,
        offline_date=None,
        is_depicted_person=False,
        today=today,
    )
    return now
