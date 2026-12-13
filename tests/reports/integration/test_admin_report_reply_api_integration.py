"""Reasoned reply and appeal decision over HTTP and PostgreSQL (story 10-18; BRQ-13 S1 steps
5-6, A3, A4, R1, 4.6; BRQ-11 S2 step 3, S4, R4, A8, A10; BRQ-02 R5)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
    ReportCaseGroupModel,
    ReportCaseModel,
    ReportReplyTemplateModel,
)
from tests.auth.staff_harness import Staff
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.reports.integration.reports_support import answer_case, seed_case, seed_user

pytestmark = pytest.mark.integration

CASES = "/v1/admin/reports/cases"
ACTIONS = "/v1/admin/reports/actions"
STATUS_CHANGED = "reports.case.status_changed"


def _headers(client: TestClient, staff: Staff) -> dict[str, str]:
    response = staff.sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _template(code: str) -> str:
    async def read(session: Any) -> UUID:
        model = ReportReplyTemplateModel
        return (
            await session.execute(
                select(model.id)
                .where(model.code == code, model.is_active.is_(True))
                .order_by(model.version.desc())
                .limit(1)
            )
        ).scalar_one()

    return str(run_db_operation(read))


def _case(case_id: UUID) -> ReportCaseModel:
    async def read(session: Any) -> ReportCaseModel:
        return (
            await session.execute(select(ReportCaseModel).where(ReportCaseModel.id == case_id))
        ).scalar_one()

    return run_db_operation(read)


def _events(case_id: UUID) -> list[dict[str, Any]]:
    async def read(session: Any) -> list[dict[str, Any]]:
        rows = await session.execute(
            select(OutboxEventModel)
            .where(
                OutboxEventModel.aggregate_id == case_id,
                OutboxEventModel.name == STATUS_CHANGED,
            )
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return [row.payload for row in rows.scalars()]

    return run_db_operation(read)


def _audit_actions(case_id: UUID) -> list[str]:
    async def read(session: Any) -> list[str]:
        rows = await session.execute(
            select(AuditActionEntryModel.action).where(AuditActionEntryModel.case_id == case_id)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _group(subject_user_id: UUID) -> UUID:
    group_id = uuid4()

    async def insert(session: Any) -> None:
        session.add(
            ReportCaseGroupModel(
                id=group_id,
                kind="target",
                target_type="user",
                target_id=subject_user_id,
                subject_user_id=subject_user_id,
                nearest_due_at=datetime.now(UTC),
            )
        )
        await session.commit()

    run_db_operation(insert)
    return group_id


def _group_due(group_id: UUID) -> datetime:
    async def read(session: Any) -> datetime:
        return (
            await session.execute(
                select(ReportCaseGroupModel.nearest_due_at).where(
                    ReportCaseGroupModel.id == group_id
                )
            )
        ).scalar_one()

    return run_db_operation(read)


def _restores_of(action_id: UUID) -> list[str]:
    async def read(session: Any) -> list[str]:
        rows = await session.execute(
            select(ModerationActionModel.restore_reason).where(
                ModerationActionModel.reverts_action_id == action_id
            )
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _reply(template_id: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "outcome": "action_taken",
        "template_id": template_id,
        "reply_text": "Thank you for your report. We reviewed it and took action.",
        "apply_to_group": True,
        "is_bad_faith": False,
    }
    body.update(overrides)
    return body


def _decision(template_id: str, outcome: str) -> dict[str, Any]:
    return {
        "appeal_outcome": outcome,
        "rule_code": "P7",
        "reason": "The messages were quoted out of context; no insult was made.",
        "template_id": template_id,
        "reply_text": "We reviewed your appeal and changed the decision.",
    }


def test_a_group_reply_answers_every_waiting_member_once_an_action_exists(
    integration_client: TestClient,
) -> None:
    subject = seed_user()
    group_id = _group(subject)
    created = datetime.now(UTC) - timedelta(days=3)
    first = seed_case(
        reporter_user_id=seed_user(),
        target_owner_user_id=subject,
        group_id=group_id,
        status="triaged",
        created_at=created,
    )
    second = seed_case(
        reporter_user_id=seed_user(),
        target_owner_user_id=subject,
        group_id=group_id,
        created_at=created + timedelta(hours=1),
    )
    moderator = _headers(integration_client, Staff("moderator"))
    template = _template("report_reply_action_taken")

    without_action = integration_client.post(
        f"{CASES}/{first}/reply", json=_reply(template), headers=moderator
    )
    wrong_template = integration_client.post(
        f"{CASES}/{first}/reply",
        json=_reply(_template("report_reply_no_violation_found")),
        headers=moderator,
    )

    assert_error_response(without_action, status=409, error_code="ADMIN_REPORT_ACTION_REQUIRED")
    assert_error_response(wrong_template, status=422, error_code="ADMIN_REPORT_TEMPLATE_NOT_FOUND")

    warned = integration_client.post(
        ACTIONS,
        json={
            "case_id": str(first),
            "action_type": "warn",
            "target_type": "user",
            "target_id": str(subject),
            "rule_code": "P7",
            "reason": "Insults towards participants in the event chat.",
            "severity": "s3",
            "restriction_kind": None,
            "duration_days": None,
            "is_interim": False,
            "is_suspected_minor": False,
            "reverts_action_id": None,
            "automated_decision_id": None,
            "evidence_ref": None,
            "authority_order_ref": None,
            "expected_target_state": None,
            "review_round": None,
        },
        headers=moderator,
    )
    assert warned.status_code == 201, warned.text

    opened = _case(first).case_number
    replied = integration_client.post(
        f"{CASES}/{first}/reply",
        json=_reply(template, reply_text=f"Report {{case_number}} ({opened}): action taken."),
        headers=moderator,
    )

    assert replied.status_code == 200, replied.text
    for case_id in (first, second):
        number = _case(case_id).case_number
        assert _case(case_id).reply_text == f"Report {number} ({number}): action taken."
    body = replied.json()
    assert (body["status"], body["outcome"]) == ("answered", "action_taken")
    assert [entry["status"] for entry in body["timeline"]][-2:] == ["decided", "answered"]
    for case_id in (first, second):
        stored = _case(case_id)
        assert stored.status == "answered"
        assert stored.reply_template_id == UUID(template)
        assert stored.appeal_until == stored.replied_at + timedelta(days=14)
        assert [event["status"] for event in _events(case_id)] == ["answered"]
        assert "reports.case.reply" in _audit_actions(case_id)
    # No member awaits a reply any more: the group keeps its last nearest deadline.
    assert _group_due(group_id) <= created + timedelta(days=20)

    again = integration_client.post(
        f"{CASES}/{second}/reply", json=_reply(template), headers=moderator
    )
    assert_error_response(again, status=409, error_code="ADMIN_REPORT_REPLY_NOT_ALLOWED")


def test_an_upheld_appeal_restores_the_action_after_the_authors_pause(
    integration_client: TestClient,
) -> None:
    subject = seed_user()
    case_id = seed_case(reporter_user_id=seed_user(), target_owner_user_id=subject)
    author = Staff("moderator")
    author_headers = _headers(integration_client, author)
    suspended = integration_client.post(
        ACTIONS,
        json={
            "case_id": str(case_id),
            "action_type": "suspend",
            "target_type": "user",
            "target_id": str(subject),
            "rule_code": "P7",
            "reason": "Threats towards participants after the meetup.",
            "severity": "s1",
            "restriction_kind": None,
            "duration_days": 14,
            "is_interim": False,
            "is_suspected_minor": False,
            "reverts_action_id": None,
            "automated_decision_id": None,
            "evidence_ref": None,
            "authority_order_ref": None,
            "expected_target_state": None,
            "review_round": None,
        },
        headers=author_headers,
    )
    assert suspended.status_code == 201, suspended.text
    action_id = UUID(suspended.json()["moderation_action_id"])
    filed = datetime.now(UTC) - timedelta(hours=1)
    appeal = seed_case(
        reporter_user_id=subject,
        kind="appeal",
        category="r15",
        severity=None,
        created_at=filed,
        target_type="platform",
        target_id=None,
        appeal_subject_type="moderation_decision",
        appeal_of_action_id=action_id,
    )
    upheld = _template("appeal_decision_upheld")

    paused = integration_client.post(
        f"{CASES}/{appeal}/appeal-decision",
        json=_decision(upheld, "upheld"),
        headers=author_headers,
    )
    not_an_appeal = integration_client.post(
        f"{CASES}/{case_id}/appeal-decision",
        json=_decision(upheld, "upheld"),
        headers=author_headers,
    )

    assert_error_response(paused, status=409, error_code="ADMIN_REPORT_APPEAL_PAUSE_ACTIVE")
    retry_at = datetime.fromisoformat(paused.json()["details"]["retry_at"])
    assert abs(retry_at - (filed + timedelta(hours=24))) < timedelta(seconds=1)
    assert_error_response(not_an_appeal, status=409, error_code="ADMIN_REPORT_NOT_AN_APPEAL")

    decided = integration_client.post(
        f"{CASES}/{appeal}/appeal-decision",
        json=_decision(upheld, "upheld"),
        headers=_headers(integration_client, Staff("admin")),
    )

    assert decided.status_code == 200, decided.text
    assert (decided.json()["status"], decided.json()["appeal_outcome"]) == ("closed", "upheld")
    stored = _case(appeal)
    assert stored.close_reason == "replied_final"
    assert _restores_of(action_id) == ["appeal_upheld"]
    assert [event["status"] for event in _events(appeal)] == ["closed"]
    assert _audit_actions(appeal) == ["reports.case.appeal_decision"]


def test_a_rejected_appeal_of_a_reply_closes_both_cases(
    integration_client: TestClient,
) -> None:
    reporter = seed_user()
    original = seed_case(reporter_user_id=reporter, target_owner_user_id=seed_user())
    replied_at = datetime.now(UTC) - timedelta(days=2)
    answer_case(
        original,
        outcome="no_violation_found",
        replied_at=replied_at,
        appeal_until=replied_at + timedelta(days=14),
    )
    appeal = seed_case(
        reporter_user_id=reporter,
        kind="appeal",
        category="r15",
        severity=None,
        target_type="platform",
        target_id=None,
        appeal_of_case_id=original,
    )

    async def mark_appealed(session: Any) -> None:
        stored = await session.get(ReportCaseModel, original)
        stored.status = "appealed"
        await session.commit()

    run_db_operation(mark_appealed)

    decided = integration_client.post(
        f"{CASES}/{appeal}/appeal-decision",
        json=_decision(_template("appeal_decision_rejected"), "rejected"),
        headers=_headers(integration_client, Staff("moderator")),
    )

    assert decided.status_code == 200, decided.text
    assert (_case(appeal).close_reason, _case(appeal).appeal_outcome) == (
        "replied_final",
        "rejected",
    )
    assert (_case(original).status, _case(original).close_reason) == (
        "closed",
        "appeal_finished",
    )
