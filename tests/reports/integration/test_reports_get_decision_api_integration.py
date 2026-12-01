"""`reports_get_decision` through the real app, database and auth (reports.yaml; BRQ-11 4.2, R3,
R4, R10, A12, AC6, AC11; BRQ-02 A16)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.modules.reports.application.operations.create_moderation_action_operation import (
    CreateActionCommand,
)
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    LiftReason,
    RestrictionKind,
    Severity,
    TargetType,
)
from app.modules.users.domain.enums import UserStatus
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import create_authenticated_user
from tests.reports.integration.reports_support import (
    create_action,
    seed_case,
    shift_action,
)

pytestmark = pytest.mark.integration


def _get(client: TestClient, user: Any, action_id: UUID | str, language: str = "en") -> Any:
    return client.get(f"/v1/reports/decisions/{action_id}", headers=headers_for(user, language))


def _suspend(subject: UUID, case_id: UUID, **changes: Any) -> UUID:
    values: dict[str, Any] = {
        "action_type": ActionType.SUSPEND,
        "actor_kind": ActorKind.STAFF,
        "actor_staff_id": uuid4(),
        "target_type": TargetType.USER,
        "target_id": subject,
        "subject_user_id": subject,
        "case_id": case_id,
        "duration_days": 14,
        "rule_code": "P12",
        "reason": "Repeated harassment of another member after a warning.",
        "severity": Severity.S2,
    }
    values.update(changes)
    return create_action(CreateActionCommand(**values))


def test_the_subject_reads_the_decision_with_the_rule_and_the_facts(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    subject = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=reporter.id, target_owner_user_id=subject.id)
    action_id = _suspend(subject.id, case_id)

    response = _get(integration_client, subject, action_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "ReportDecisionResponse")
    assert body["decision_type"] == "suspend" and body["title"] == "Suspension"
    assert body["rule"] == {"code": "P12", "title": "Harassment, threats or doxxing"}
    assert body["facts"].startswith("Repeated harassment")
    assert body["status"] == "active" and body["can_appeal"] is True
    assert body["restriction_kind"] is None and body["appeal_case_id"] is None
    assert datetime.fromisoformat(body["ends_at"]) - datetime.fromisoformat(
        body["starts_at"]
    ) == timedelta(days=14)
    assert datetime.fromisoformat(body["appeal_until"]) - datetime.fromisoformat(
        body["decided_at"]
    ) == timedelta(days=14)
    assert body["target"]["target_type"] == "user" and body["target"]["target_id"] == str(
        subject.id
    )
    # The reporter never appears (R4).
    assert str(reporter.id) not in response.text
    assert "reporter" not in response.text


def test_the_title_and_rule_are_localized(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    subject = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=reporter.id, target_owner_user_id=subject.id)
    action_id = _suspend(subject.id, case_id, rule_code="R6")

    body = _get(integration_client, subject, action_id, language="ru").json()

    assert body["title"] == "Приостановка аккаунта"
    assert body["rule"] == {"code": "R6", "title": "Травля или преследование"}


def test_only_the_subject_can_read_and_non_decisions_are_not_found(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    subject = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=reporter.id, target_owner_user_id=subject.id)
    suspension = _suspend(subject.id, case_id)
    restore = create_action(
        CreateActionCommand(
            action_type=ActionType.RESTORE,
            actor_kind=ActorKind.STAFF,
            actor_staff_id=uuid4(),
            case_id=case_id,
            reverts_action_id=suspension,
            restore_reason=LiftReason.APPEAL_UPHELD,
        )
    )

    for response in (
        _get(integration_client, reporter, suspension),
        _get(integration_client, subject, uuid4()),
        _get(integration_client, subject, restore),
    ):
        assert_error_response(response, status=404, error_code="REPORT_DECISION_NOT_FOUND")
    assert _get(integration_client, subject, "nope").status_code == 422
    assert integration_client.get(f"/v1/reports/decisions/{suspension}").status_code == 401


def test_a_reverted_decision_shows_reverted_and_cannot_be_appealed(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    subject = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=reporter.id, target_owner_user_id=subject.id)
    suspension = _suspend(subject.id, case_id)
    create_action(
        CreateActionCommand(
            action_type=ActionType.RESTORE,
            actor_kind=ActorKind.STAFF,
            actor_staff_id=uuid4(),
            case_id=case_id,
            reverts_action_id=suspension,
        )
    )

    body = _get(integration_client, subject, suspension).json()

    assert (body["status"], body["can_appeal"]) == ("reverted", False)


def test_an_ended_decision_with_a_closed_window_has_no_appeal(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    subject = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=reporter.id, target_owner_user_id=subject.id)
    suspension = _suspend(subject.id, case_id)
    past = datetime.now(UTC) - timedelta(days=1)
    shift_action(
        suspension,
        starts_at=past - timedelta(days=14),
        ends_at=past,
        appeal_until=past,
    )

    body = _get(integration_client, subject, suspension).json()

    assert body["status"] == "ended"
    assert body["appeal_until"] is None and body["can_appeal"] is False


def test_a_filed_appeal_is_named_and_closes_the_appeal_path(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    subject = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=reporter.id, target_owner_user_id=subject.id)
    suspension = _suspend(subject.id, case_id)
    appeal = seed_case(
        reporter_user_id=subject.id,
        kind="appeal",
        category="r15",
        appeal_subject_type="moderation_decision",
        appeal_of_action_id=suspension,
    )

    body = _get(integration_client, subject, suspension).json()

    assert body["appeal_case_id"] == str(appeal) and body["can_appeal"] is False


def test_a_scheduled_ban_and_a_restriction_kind_are_shown(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    subject = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=reporter.id, target_owner_user_id=subject.id)
    ban = _suspend(subject.id, case_id, action_type=ActionType.BAN, duration_days=None)
    restriction = _suspend(
        subject.id,
        case_id,
        action_type=ActionType.RESTRICT,
        restriction_kind=RestrictionKind.APPROVAL_ONLY_JOINING,
        duration_days=7,
    )

    ban_body = _get(integration_client, subject, ban).json()
    restriction_body = _get(integration_client, subject, restriction).json()

    assert ban_body["status"] == "scheduled" and ban_body["ends_at"] is None
    assert restriction_body["restriction_kind"] == "approval_only_joining"
    assert restriction_body["decision_type"] == "restrict"


def test_a_banned_account_in_a_restricted_session_can_read_its_decision(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    banned = create_authenticated_user(
        integration_client, integration_settings, status=UserStatus.BANNED
    )
    case_id = seed_case(reporter_user_id=reporter.id, target_owner_user_id=banned.id)
    ban = _suspend(
        banned.id, case_id, action_type=ActionType.BAN, duration_days=None, severity=Severity.S1
    )

    response = _get(integration_client, banned, ban)

    assert response.status_code == 200, response.text
    assert response.json()["decision_type"] == "ban"
