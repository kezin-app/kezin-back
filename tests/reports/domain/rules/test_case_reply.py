"""Reply and appeal decision rules (story 10-18; BRQ-13 A4, 4.6; BRQ-11 R4, A8)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.modules.reports.domain.entities import ReplyTemplateRecord
from app.modules.reports.domain.enums import (
    CaseKind,
    CaseOutcome,
    CaseStatus,
    ReplyTemplatePurpose,
    Severity,
)
from app.modules.reports.domain.exceptions import (
    AdminReportAppealPauseActiveError,
    AdminReportFieldInvalidError,
    AdminReportReplyNotAllowedError,
    AdminReportTemplateNotFoundError,
)
from app.modules.reports.domain.rules.case_reply import (
    awaits_answer,
    check_appeal_pause,
    check_bad_faith,
    check_reply_allowed,
    check_template,
    decides_case,
    fill_case_number,
    is_due_to_close,
    template_purposes,
)

FILED = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
STAFF = uuid4()


def _template(purpose: ReplyTemplatePurpose, outcome: str | None) -> ReplyTemplateRecord:
    return ReplyTemplateRecord(uuid4(), "code", purpose, outcome, {})


@pytest.mark.parametrize(
    ("kind", "status"),
    [
        (CaseKind.APPEAL, CaseStatus.RECEIVED),
        (CaseKind.STAFF_REPORT, CaseStatus.TRIAGED),
        (CaseKind.REPORT, CaseStatus.ANSWERED),
        (CaseKind.GUEST_COMPLAINT, CaseStatus.CLOSED),
    ],
)
def test_only_a_report_or_guest_complaint_awaiting_its_reply_is_answered(
    kind: CaseKind, status: CaseStatus
) -> None:
    with pytest.raises(AdminReportReplyNotAllowedError):
        check_reply_allowed(kind, status)


def test_bad_faith_marks_only_an_unfounded_report() -> None:
    check_bad_faith(CaseOutcome.NO_VIOLATION_FOUND, True)
    with pytest.raises(AdminReportFieldInvalidError):
        check_bad_faith(CaseOutcome.ACTION_TAKEN, True)


def test_the_template_must_serve_the_purpose_and_the_outcome() -> None:
    guest = _template(ReplyTemplatePurpose.GUEST_REPLY, "action_taken")
    check_template(guest, ReplyTemplatePurpose.GUEST_REPLY, "action_taken")
    check_template(
        _template(ReplyTemplatePurpose.REPORT_REPLY, None),
        ReplyTemplatePurpose.REPORT_REPLY,
        "no_violation_found",
    )
    for template, purpose, outcome in [
        (None, ReplyTemplatePurpose.REPORT_REPLY, "action_taken"),
        (guest, ReplyTemplatePurpose.REPORT_REPLY, "action_taken"),
        (guest, ReplyTemplatePurpose.GUEST_REPLY, "no_violation_found"),
    ]:
        with pytest.raises(AdminReportTemplateNotFoundError):
            check_template(template, purpose, outcome)


def test_the_authors_own_s1_decision_waits_24_hours_from_the_appeal() -> None:
    with pytest.raises(AdminReportAppealPauseActiveError) as raised:
        check_appeal_pause(
            decided_by_staff_id=STAFF,
            decision_severity=Severity.S1,
            reviewer_staff_id=STAFF,
            appeal_created_at=FILED,
            now=FILED + timedelta(hours=23),
        )
    assert raised.value.details == {"retry_at": FILED + timedelta(hours=24)}


@pytest.mark.parametrize(
    ("author", "severity", "elapsed"),
    [
        (uuid4(), Severity.S1, timedelta(hours=1)),
        (STAFF, Severity.S2, timedelta(hours=1)),
        (STAFF, Severity.S1, timedelta(hours=24)),
        (None, Severity.S1, timedelta(hours=1)),
    ],
)
def test_another_reviewer_a_lower_severity_or_an_elapsed_pause_decides_at_once(
    author: UUID | None, severity: Severity, elapsed: timedelta
) -> None:
    check_appeal_pause(
        decided_by_staff_id=author,
        decision_severity=severity,
        reviewer_staff_id=STAFF,
        appeal_created_at=FILED,
        now=FILED + elapsed,
    )


@pytest.mark.parametrize("kind", [CaseKind.EVENT_REVIEW, CaseKind.STAFF_REPORT])
def test_an_action_decides_a_case_without_a_reply_step(kind: CaseKind) -> None:
    assert decides_case(kind, CaseStatus.RECEIVED, is_interim=False)
    assert decides_case(kind, CaseStatus.TRIAGED, is_interim=False)
    assert not decides_case(kind, CaseStatus.TRIAGED, is_interim=True)
    assert not decides_case(kind, CaseStatus.DECIDED, is_interim=False)
    assert not awaits_answer(kind, CaseStatus.DECIDED)
    assert template_purposes(kind) == frozenset()


def test_a_report_is_decided_by_its_reply_and_closes_after_it() -> None:
    assert not decides_case(CaseKind.REPORT, CaseStatus.RECEIVED, is_interim=False)
    assert awaits_answer(CaseKind.REPORT, CaseStatus.DECIDED)
    assert not is_due_to_close(
        CaseKind.REPORT,
        CaseStatus.DECIDED,
        appeal_until_at=None,
        decided_at=FILED - timedelta(days=30),
        now=FILED,
    )


@pytest.mark.parametrize(("days", "due"), [(14, True), (13, False)])
def test_a_decided_staff_case_closes_14_days_after_the_decision(days: int, due: bool) -> None:
    assert (
        is_due_to_close(
            CaseKind.STAFF_REPORT,
            CaseStatus.DECIDED,
            appeal_until_at=None,
            decided_at=FILED - timedelta(days=days),
            now=FILED,
        )
        is due
    )


def test_each_case_gets_its_own_number_in_a_grouped_reply() -> None:
    text = "Report {case_number}: KZ-2026-000001 is handled."

    filled = fill_case_number(text, "KZ-2026-000002", opened_case_number="KZ-2026-000001")

    assert filled == "Report KZ-2026-000002: KZ-2026-000002 is handled."


def test_a_reply_that_grows_past_the_limit_is_refused() -> None:
    with pytest.raises(AdminReportFieldInvalidError):
        fill_case_number("x" * 3990 + "{case_number}", "KZ-2026-000002")
