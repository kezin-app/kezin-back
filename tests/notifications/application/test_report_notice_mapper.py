from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.modules.notifications.application.dto import GuestCaseEmail
from app.modules.notifications.application.mappers.report_notice_mapper import (
    automated_decision_applied_draft,
    automated_decision_lifted_draft,
    case_received_draft,
    case_status_draft,
    guest_case_email,
    moderation_decision_draft,
    moderation_reverted_draft,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import (
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)

REPORTER = uuid4()
SUBJECT = uuid4()
CASE = uuid4()
SOURCE = uuid4()
AT = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def _created(**changes: Any) -> dict[str, Any]:
    return {
        "case_id": str(CASE),
        "case_number": "KZ-2026-000123",
        "kind": "report",
        "source": "app",
        "reporter_user_id": str(REPORTER),
        "target_type": "user",
        "target_id": str(SUBJECT),
        "target_owner_user_id": str(SUBJECT),
        "target_title": "A person",
        "category": "r6",
        "severity": "s3",
        "status": "received",
        "created_at": AT.isoformat(),
        "due_at": AT.isoformat(),
        "review_due_at": None,
        "appeal_subject_type": None,
        "appeal_subject_id": None,
    } | changes


def _status(**changes: Any) -> dict[str, Any]:
    return {
        "case_id": str(CASE),
        "case_number": "KZ-2026-000123",
        "kind": "report",
        "reporter_user_id": str(REPORTER),
        "reporter_email": None,
        "previous_status": "decided",
        "status": "answered",
        "outcome": "action_taken",
        "appeal_outcome": None,
        "appeal_until": AT.isoformat(),
        "notify_subject_user_id": str(REPORTER),
        "occurred_at": AT.isoformat(),
    } | changes


def _action(**changes: Any) -> dict[str, Any]:
    return {
        "action_id": str(uuid4()),
        "case_id": str(CASE),
        "group_id": None,
        "actor_kind": "staff",
        "action_type": "suspend",
        "restriction_kind": None,
        "target_type": "user",
        "target_id": str(SUBJECT),
        "subject_user_id": str(SUBJECT),
        "expected_target_state": None,
        "review_round": None,
        "rule_code": "P7",
        "severity": "s3",
        "is_interim": False,
        "is_suspected_minor": False,
        "starts_at": AT.isoformat(),
        "ends_at": "2026-12-12T09:00:00+00:00",
        "appeal_until": "2026-12-19T09:00:00+00:00",
        "occurred_at": AT.isoformat(),
    } | changes


def _automated(**changes: Any) -> dict[str, Any]:
    return {
        "automated_decision_id": str(uuid4()),
        "user_id": str(SUBJECT),
        "decision_type": "approval_only_joining",
        "subject_type": "event",
        "subject_id": str(uuid4()),
        "metric_name": "attendance_last_10_confirmed",
        "metric_value": 40,
        "threshold": 50,
        "unit": "percent",
        "applied_at": AT.isoformat(),
        "ends_at": None,
        "appeal_until": None,
    } | changes


def test_a_new_case_is_n10_received_for_the_reporter_with_the_case_as_request() -> None:
    draft = case_received_draft(_created(), SOURCE)

    assert draft is not None
    assert draft.recipient_ids == (REPORTER,)
    assert (draft.type, draft.variant) == (
        NotificationType.CASE_UPDATE,
        NotificationVariant.RECEIVED,
    )
    assert draft.params == {"case_number": "KZ-2026-000123"}
    assert draft.target == NotificationTarget(type=NotificationTargetType.REQUEST, request_id=CASE)
    assert draft.source_outbox_id == SOURCE


def test_a_case_without_a_reporter_or_with_the_invitation_owner_as_reporter_creates_nothing() -> (
    None
):
    assert (
        case_received_draft(_created(reporter_user_id=None, kind="guest_complaint"), SOURCE) is None
    )
    invitation = _created(
        reporter_user_id=str(SUBJECT), target_type="invitation", target_owner_user_id=str(SUBJECT)
    )
    assert case_received_draft(invitation, SOURCE) is None


def test_a_reply_is_n10_answered_for_the_reporter_and_the_notified_subject() -> None:
    other = uuid4()

    draft = case_status_draft(_status(notify_subject_user_id=str(other)), SOURCE)

    assert draft is not None
    assert draft.recipient_ids == (REPORTER, other)
    assert draft.variant is NotificationVariant.ANSWERED
    assert draft.target.request_id == CASE


def test_another_status_is_n10_status_changed_and_a_staff_case_notifies_nobody() -> None:
    closed = case_status_draft(_status(status="closed"), SOURCE)

    assert closed is not None and closed.variant is NotificationVariant.STATUS_CHANGED
    staff = _status(kind="staff_report", reporter_user_id=None, notify_subject_user_id=None)
    assert case_status_draft(staff, SOURCE) is None


def test_a_guest_complaint_gets_an_e_mail_with_the_case_number_and_no_center_item() -> None:
    payload = _status(
        kind="guest_complaint",
        reporter_user_id=None,
        reporter_email=" guest@example.com ",
        notify_subject_user_id=None,
    )

    assert case_status_draft(payload, SOURCE) is None
    email = guest_case_email(payload)
    assert email == GuestCaseEmail(
        "guest@example.com", "KZ-2026-000123", NotificationVariant.ANSWERED
    )
    assert "guest@example.com" not in repr(email)
    assert guest_case_email(_status()) is None


def test_a_moderation_action_is_n11_with_the_rule_the_dates_and_the_action_as_decision() -> None:
    payload = _action()

    draft = moderation_decision_draft(payload, SOURCE)

    assert draft is not None
    assert draft.recipient_ids == (SUBJECT,)
    assert (draft.type, draft.variant) == (
        NotificationType.DECISION_APPLIED,
        NotificationVariant.APPLIED,
    )
    assert draft.params == {
        "rule_code": "P7",
        "ends_at": datetime(2026, 12, 12, 9, 0, tzinfo=UTC),
        "appeal_until": datetime(2026, 12, 19, 9, 0, tzinfo=UTC),
    }
    assert draft.target == NotificationTarget(
        type=NotificationTargetType.DECISION, decision_id=UUID(payload["action_id"])
    )


def test_a_moderation_action_names_neither_a_reporter_nor_a_case() -> None:
    draft = moderation_decision_draft(_action(), SOURCE)

    assert draft is not None
    assert set(draft.params) <= {"rule_code", "ends_at", "appeal_until"}
    assert str(REPORTER) not in repr(draft)
    assert str(CASE) not in repr(draft)


def test_an_action_without_a_subject_or_that_restricts_nobody_creates_nothing() -> None:
    assert moderation_decision_draft(_action(subject_user_id=None), SOURCE) is None
    assert moderation_decision_draft(_action(action_type="approve_event"), SOURCE) is None
    assert moderation_decision_draft(_action(action_type="restore"), SOURCE) is None


@pytest.mark.parametrize(
    ("action_type", "variant"),
    [
        ("suspend", NotificationVariant.LIFTED),
        ("ban", NotificationVariant.LIFTED),
        ("restrict", NotificationVariant.LIFTED),
        ("hide_profile_photo", NotificationVariant.REVERSED),
        ("hide_content", NotificationVariant.REVERSED),
        ("remove_content", NotificationVariant.REVERSED),
        ("unpublish_event", NotificationVariant.REVERSED),
        ("cancel_event", NotificationVariant.REVERSED),
        ("decline_event", NotificationVariant.REVERSED),
    ],
)
def test_a_reverted_action_is_n11_on_the_reverted_decision(
    action_type: str, variant: NotificationVariant
) -> None:
    reverted = uuid4()
    payload = {
        "action_id": str(uuid4()),
        "reverted_action_id": str(reverted),
        "reverted_action_type": action_type,
        "subject_user_id": str(SUBJECT),
    }

    draft = moderation_reverted_draft(payload, SOURCE)

    assert draft is not None
    assert draft.recipient_ids == (SUBJECT,)
    assert draft.type is NotificationType.DECISION_APPLIED
    assert draft.variant is variant
    assert draft.params == {}
    assert draft.target.decision_id == reverted
    assert moderation_reverted_draft(payload | {"subject_user_id": None}, SOURCE) is None


def test_cancelling_a_measure_that_never_started_notifies_nobody() -> None:
    payload = {
        "action_id": str(uuid4()),
        "reverted_action_id": str(uuid4()),
        "reverted_action_type": "ban",
        "subject_user_id": str(SUBJECT),
    }

    assert moderation_reverted_draft(payload | {"reverted_was_applied": False}, SOURCE) is None
    assert moderation_reverted_draft(payload | {"reverted_was_applied": True}, SOURCE) is not None


def test_an_automated_decision_is_n11_applied_and_its_lift_n11_lifted() -> None:
    applied = _automated()

    draft = automated_decision_applied_draft(applied, SOURCE)

    assert draft.recipient_ids == (SUBJECT,)
    assert draft.variant is NotificationVariant.APPLIED
    assert draft.params == {"ends_at": None, "appeal_until": None}
    assert draft.target.decision_id == UUID(applied["automated_decision_id"])
    lifted = automated_decision_lifted_draft(
        {
            "automated_decision_id": applied["automated_decision_id"],
            "user_id": str(SUBJECT),
            "decision_type": "approval_only_joining",
            "subject_id": applied["subject_id"],
            "lift_reason": "metric_recovered",
            "lifted_at": AT.isoformat(),
        },
        SOURCE,
    )
    assert lifted.variant is NotificationVariant.LIFTED
    assert lifted.params == {}
    assert lifted.target.decision_id == draft.target.decision_id
