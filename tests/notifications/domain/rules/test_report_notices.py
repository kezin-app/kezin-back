from uuid import uuid4

import pytest

from app.modules.notifications.domain.enums import NotificationVariant
from app.modules.notifications.domain.rules.report_notices import (
    N11_ACTION_TYPES,
    case_created_recipients,
    case_status_recipients,
    n10_status_variant,
    notifies_moderation_subject,
    sends_guest_email,
)

REPORTER = uuid4()
OWNER = uuid4()


def test_a_reply_is_answered_and_every_other_change_is_a_status_change() -> None:
    assert n10_status_variant("answered") is NotificationVariant.ANSWERED
    for status in ("triaged", "decided", "appealed", "closed"):
        assert n10_status_variant(status) is NotificationVariant.STATUS_CHANGED


def test_a_new_case_goes_to_its_reporter_only() -> None:
    assert case_created_recipients(REPORTER, "user", OWNER) == (REPORTER,)
    assert case_created_recipients(None, "platform", None) == ()


def test_the_owner_of_a_reported_invitation_never_gets_an_n10() -> None:
    assert case_created_recipients(OWNER, "invitation", OWNER) == ()
    assert case_created_recipients(REPORTER, "invitation", OWNER) == (REPORTER,)


def test_a_status_change_goes_to_the_reporter_and_the_subject_once_each() -> None:
    other = uuid4()

    assert case_status_recipients(REPORTER, REPORTER) == (REPORTER,)
    assert case_status_recipients(REPORTER, other) == (REPORTER, other)
    assert case_status_recipients(None, other) == (other,)
    assert case_status_recipients(REPORTER, None) == (REPORTER,)
    assert case_status_recipients(None, None) == ()


def test_only_a_guest_complaint_with_an_address_is_e_mailed() -> None:
    assert sends_guest_email("guest_complaint", "guest@example.com") is True
    assert sends_guest_email("guest_complaint", None) is False
    assert sends_guest_email("guest_complaint", "  ") is False
    assert sends_guest_email("report", "guest@example.com") is False


@pytest.mark.parametrize("action_type", sorted(N11_ACTION_TYPES))
def test_a_restrictive_action_on_a_user_notifies_its_subject(action_type: str) -> None:
    assert notifies_moderation_subject(action_type, OWNER) is True
    assert notifies_moderation_subject(action_type, None) is False


@pytest.mark.parametrize(
    "action_type", ["approve_event", "decline_event", "restore", "lift_automated_decision"]
)
def test_an_action_that_restricts_nobody_or_has_its_own_notice_creates_no_n11(
    action_type: str,
) -> None:
    assert notifies_moderation_subject(action_type, OWNER) is False
