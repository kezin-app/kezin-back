"""Age checks, the automated decisions list and invitation-report files over HTTP and PostgreSQL
(story 10-19; BRQ-13 A7, S9 steps 2-5, R15, A24, A25, AC20, AC21; BRQ-01 A15; BRQ-11 S4, R7,
A8, A13; BRQ-07 A6)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import (
    AuditAccessEntryModel,
    AuditActionEntryModel,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
    ReportCaseGroupModel,
    ReportCaseModel,
    ReportReplyTemplateModel,
)
from tests.auth.staff_harness import Staff
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.reports.integration.reports_support import seed_case, seed_decision, seed_user

pytestmark = pytest.mark.integration

ACTIONS = "/v1/admin/reports/actions"
DECISIONS = "/v1/admin/reports/automated-decisions"
FILES = "/v1/admin/reports/invitation-files"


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


def _outbox(name: str, aggregate_id: UUID) -> list[dict[str, Any]]:
    async def read(session: Any) -> list[dict[str, Any]]:
        rows = await session.execute(
            select(OutboxEventModel.payload).where(
                OutboxEventModel.name == name, OutboxEventModel.aggregate_id == aggregate_id
            )
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _row(model: Any, row_id: UUID) -> Any:
    async def read(session: Any) -> Any:
        return (await session.execute(select(model).where(model.id == row_id))).scalar_one()

    return run_db_operation(read)


def _audit_actions(object_id: UUID) -> list[str]:
    async def read(session: Any) -> list[str]:
        rows = await session.execute(
            select(AuditActionEntryModel.action).where(AuditActionEntryModel.object_id == object_id)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _access_kinds(object_id: UUID) -> list[str]:
    async def read(session: Any) -> list[str]:
        rows = await session.execute(
            select(AuditAccessEntryModel.access_kind).where(
                AuditAccessEntryModel.object_id == object_id
            )
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _group_actions(group_id: UUID) -> list[ModerationActionModel]:
    async def read(session: Any) -> list[ModerationActionModel]:
        rows = await session.execute(
            select(ModerationActionModel).where(ModerationActionModel.group_id == group_id)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _suspect_minor(client: TestClient, headers: dict[str, str]) -> tuple[UUID, UUID]:
    """A staff case about a user and the suspected-minor suspension written on it."""
    subject = seed_user()
    case_id = seed_case(reporter_user_id=seed_user(), target_owner_user_id=subject, category="r2")
    response = client.post(
        ACTIONS,
        json={
            "case_id": str(case_id),
            "action_type": "suspend",
            "target_type": "user",
            "target_id": str(subject),
            "rule_code": "P1",
            "reason": "The profile and the report say the person is 16.",
            "severity": "s1",
            "restriction_kind": None,
            "duration_days": None,
            "is_interim": False,
            "is_suspected_minor": True,
            "reverts_action_id": None,
            "automated_decision_id": None,
            "evidence_ref": None,
            "authority_order_ref": None,
            "expected_target_state": None,
            "review_round": None,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["moderation_action_id"]), subject


def _age_check(outcome: str, reason: str = "A passport copy shows the person is 19.") -> dict:
    return {"outcome": outcome, "rule_code": "P1", "reason": reason, "evidence_ref": "doc-1912"}


def test_a_refuted_age_check_restores_the_suspension_once(
    integration_client: TestClient,
) -> None:
    moderator = _headers(integration_client, Staff("moderator"))
    support = _headers(integration_client, Staff("support"))
    action_id, _subject = _suspect_minor(integration_client, moderator)
    url = f"{ACTIONS}/{action_id}/age-check"

    blank = integration_client.post(url, json=_age_check("refuted", "   "), headers=moderator)
    forbidden = integration_client.post(url, json=_age_check("refuted"), headers=support)
    unknown = integration_client.post(
        f"{ACTIONS}/{uuid4()}/age-check", json=_age_check("refuted"), headers=moderator
    )
    assert_error_response(blank, status=422, error_code="ADMIN_REPORT_RULE_REQUIRED")
    assert forbidden.status_code == 403
    assert_error_response(unknown, status=404, error_code="REPORT_DECISION_NOT_FOUND")

    resolved = integration_client.post(url, json=_age_check("refuted"), headers=moderator)

    assert resolved.status_code == 200, resolved.text
    body = resolved.json()
    assert body["moderation_action_id"] == str(action_id)
    assert body["age_check_outcome"] == "refuted"
    assert body["status"] == "reverted"
    restore = _row(ModerationActionModel, UUID(body["reverted_by_action_id"]))
    assert (restore.action_type, restore.restore_reason) == ("restore", "moderator_lifted")
    assert restore.evidence_ref == "doc-1912"
    stored = _row(ModerationActionModel, action_id)
    assert stored.age_check_decided_by is not None
    assert len(_outbox("reports.moderation_action.reverted", restore.id)) == 1
    assert _outbox("reports.age_check.confirmed", action_id) == []
    assert "reports.age_check.resolve" in _audit_actions(action_id)

    again = integration_client.post(url, json=_age_check("confirmed_minor"), headers=moderator)
    assert_error_response(again, status=409, error_code="ADMIN_REPORT_AGE_CHECK_NOT_PENDING")


def test_a_confirmed_minor_keeps_the_suspension_and_emits_the_confirmation(
    integration_client: TestClient,
) -> None:
    moderator = _headers(integration_client, Staff("moderator"))
    action_id, subject = _suspect_minor(integration_client, moderator)

    resolved = integration_client.post(
        f"{ACTIONS}/{action_id}/age-check", json=_age_check("confirmed_minor"), headers=moderator
    )

    assert resolved.status_code == 200, resolved.text
    body = resolved.json()
    assert (body["age_check_outcome"], body["status"]) == ("confirmed_minor", "active")
    assert body["reverted_by_action_id"] is None
    (payload,) = _outbox("reports.age_check.confirmed", action_id)
    assert payload["user_id"] == str(subject)
    assert payload["action_id"] == str(action_id)


def test_automated_decisions_are_listed_by_user_and_status(
    integration_client: TestClient,
) -> None:
    support = _headers(integration_client, Staff("support"))
    user = seed_user()
    now = datetime.now(UTC)
    applied = seed_decision(user, applied_at=now - timedelta(days=1))
    lifted = seed_decision(
        user,
        decision_type="approval_only_joining",
        metric_name="attendance_last_10_confirmed",
        metric_value=40,
        threshold=50,
        unit="percent",
        ends_at=None,
        status="lifted",
        applied_at=now - timedelta(days=3),
        lifted_at=now - timedelta(days=2),
        lift_reason="moderator_lifted",
    )

    listed = integration_client.get(DECISIONS, params={"user_id": str(user)}, headers=support)
    only_lifted = integration_client.get(
        DECISIONS, params={"user_id": str(user), "status": "lifted"}, headers=support
    )
    bad_sort = integration_client.get(DECISIONS, params={"sort_key": "user_id"}, headers=support)

    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert [item["automated_decision_id"] for item in body["items"]] == [
        str(applied),
        str(lifted),
    ]
    assert body["pagination"]["total_items"] == 2
    first = body["items"][0]
    assert (first["decision_type"], first["unit"], first["status"]) == (
        "invitation_cooldown",
        "count",
        "applied",
    )
    assert [item["lift_reason"] for item in only_lifted.json()["items"]] == ["moderator_lifted"]
    assert_error_response(bad_sort, status=422, error_code="INVALID_SORT_KEY")


def _invitation_file(sender: UUID, *, reports: int = 3) -> tuple[UUID, list[UUID]]:
    """An open file of the sender with one-tap reports of different invitees on day 0, 2, 5."""
    group_id = uuid4()
    start = datetime.now(UTC) - timedelta(days=6)

    async def insert(session: Any) -> None:
        session.add(
            ReportCaseGroupModel(
                id=group_id,
                kind="invitation_sender",
                subject_user_id=sender,
                nearest_due_at=start + timedelta(days=20),
                opened_at=start,
            )
        )
        await session.commit()

    run_db_operation(insert)
    case_ids = [
        seed_case(
            reporter_user_id=seed_user(),
            target_owner_user_id=sender,
            target_type="invitation",
            target_id=uuid4(),
            category="r11",
            description=None,
            severity=None,
            group_id=group_id,
            created_at=start + timedelta(days=day),
        )
        for day in (0, 2, 5)[:reports]
    ]
    return group_id, case_ids


def _resolution(template: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "decision": "warning",
        "rule_code": "P12",
        "reason": "Invitations were sent in bulk to people unrelated to the event.",
        "cooldown_days": None,
        "template_id": template,
    }
    body.update(overrides)
    return body


def test_an_invitation_file_shows_every_report_with_its_own_deadline(
    integration_client: TestClient,
) -> None:
    support = _headers(integration_client, Staff("support"))
    sender = seed_user()
    group_id, case_ids = _invitation_file(sender)
    target_group = uuid4()

    async def insert_target_group(session: Any) -> None:
        session.add(
            ReportCaseGroupModel(
                id=target_group,
                kind="target",
                target_type="user",
                target_id=sender,
                subject_user_id=sender,
                nearest_due_at=datetime.now(UTC),
            )
        )
        await session.commit()

    run_db_operation(insert_target_group)

    opened = integration_client.get(f"{FILES}/{group_id}", headers=support)
    unknown = integration_client.get(f"{FILES}/{uuid4()}", headers=support)
    not_a_file = integration_client.get(f"{FILES}/{target_group}", headers=support)

    assert opened.status_code == 200, opened.text
    body = opened.json()
    assert (body["group_id"], body["status"], body["decision"]) == (str(group_id), "open", None)
    assert body["sender"]["user_id"] == str(sender)
    assert [report["case_id"] for report in body["reports"]] == [str(c) for c in case_ids]
    for report, case_id in zip(body["reports"], case_ids, strict=True):
        stored = _row(ReportCaseModel, case_id)
        assert datetime.fromisoformat(report["due_at"].replace("Z", "+00:00")) == stored.due_at
        assert report["reporter"] is not None
        assert report["event"] is None
    assert body["is_overdue"] is False
    history = body["sender_history"]
    assert (history["sent_total"], history["cooldowns"]) == (0, [])
    assert body["earlier_restrictions"] == []
    assert _access_kinds(group_id) == ["invitation_file_view"]
    assert_error_response(unknown, status=404, error_code="ADMIN_REPORT_FILE_NOT_FOUND")
    assert_error_response(not_a_file, status=404, error_code="ADMIN_REPORT_FILE_NOT_FOUND")


def test_a_warning_decides_the_file_once_and_answers_every_reporter(
    integration_client: TestClient,
) -> None:
    moderator = _headers(integration_client, Staff("moderator"))
    support = _headers(integration_client, Staff("support"))
    sender = seed_user()
    group_id, case_ids = _invitation_file(sender)
    url = f"{FILES}/{group_id}/resolution"
    taken = _template("invitation_file_action_taken")

    forbidden = integration_client.post(url, json=_resolution(taken), headers=support)
    no_rule = integration_client.post(
        url, json=_resolution(taken, rule_code=None), headers=moderator
    )
    wrong_template = integration_client.post(
        url,
        json=_resolution(_template("invitation_file_no_violation_found")),
        headers=moderator,
    )
    report_template = integration_client.post(
        url, json=_resolution(_template("report_reply_action_taken")), headers=moderator
    )
    days_on_warning = integration_client.post(
        url, json=_resolution(taken, cooldown_days=7), headers=moderator
    )
    assert forbidden.status_code == 403
    assert_error_response(no_rule, status=422, error_code="ADMIN_REPORT_RULE_REQUIRED")
    assert_error_response(wrong_template, status=422, error_code="ADMIN_REPORT_TEMPLATE_NOT_FOUND")
    assert_error_response(report_template, status=422, error_code="ADMIN_REPORT_TEMPLATE_NOT_FOUND")
    assert_error_response(days_on_warning, status=422, error_code="ADMIN_REPORT_DURATION_INVALID")
    assert _group_actions(group_id) == []

    resolved = integration_client.post(url, json=_resolution(taken), headers=moderator)

    assert resolved.status_code == 200, resolved.text
    body = resolved.json()
    assert (body["status"], body["decision"]) == ("replied", "warning")
    assert body["decided_at"] is not None
    assert [report["status"] for report in body["reports"]] == ["answered"] * 3
    (warning,) = _group_actions(group_id)
    assert (warning.action_type, warning.subject_user_id, warning.case_id) == (
        "warn",
        sender,
        None,
    )
    assert len(_outbox("reports.moderation_action.applied", warning.id)) == 1
    assert [item["moderation_action_id"] for item in body["earlier_restrictions"]] == [
        str(warning.id)
    ]
    for case_id in case_ids:
        stored = _row(ReportCaseModel, case_id)
        assert (stored.status, stored.outcome) == ("answered", "action_taken")
        assert stored.case_number in (stored.reply_text or "")
        (event,) = _outbox("reports.case.status_changed", case_id)
        assert event["status"] == "answered"
        assert event["notify_subject_user_id"] != str(sender)
        assert _audit_actions(case_id) == ["reports.case.reply"]
    assert _audit_actions(group_id) == ["reports.invitation_file.resolve"]

    again = integration_client.post(url, json=_resolution(taken), headers=moderator)
    assert_error_response(again, status=409, error_code="ADMIN_REPORT_FILE_ALREADY_DECIDED")


def test_an_active_automatic_cooldown_is_confirmed_without_a_second_action(
    integration_client: TestClient,
) -> None:
    moderator = _headers(integration_client, Staff("moderator"))
    sender = seed_user()
    group_id, case_ids = _invitation_file(sender)
    automatic = seed_decision(sender)
    url = f"{FILES}/{group_id}/resolution"

    resolved = integration_client.post(
        url,
        json=_resolution(_template("invitation_file_action_taken"), decision="invitation_cooldown"),
        headers=moderator,
    )

    assert resolved.status_code == 200, resolved.text
    body = resolved.json()
    assert (body["status"], body["decision"]) == ("replied", "invitation_cooldown")
    assert _group_actions(group_id) == []
    (cooldown,) = body["sender_history"]["cooldowns"]
    assert (cooldown["cooldown_id"], cooldown["source"], cooldown["active"]) == (
        str(automatic),
        "automated",
        True,
    )
    assert all(_row(ReportCaseModel, c).outcome == "action_taken" for c in case_ids)


def test_a_cooldown_without_an_automatic_one_restricts_inviting_for_the_given_days(
    integration_client: TestClient,
) -> None:
    moderator = _headers(integration_client, Staff("moderator"))
    sender = seed_user()
    group_id, _ = _invitation_file(sender, reports=2)
    url = f"{FILES}/{group_id}/resolution"
    template = _template("invitation_file_action_taken")
    # An automatic cooldown past its end that the expiry job has not swept is not confirmed.
    seed_decision(sender, ends_at=datetime.now(UTC) - timedelta(minutes=1))

    no_days = integration_client.post(
        url, json=_resolution(template, decision="invitation_cooldown"), headers=moderator
    )
    assert_error_response(no_days, status=422, error_code="ADMIN_REPORT_DURATION_INVALID")

    resolved = integration_client.post(
        url,
        json=_resolution(template, decision="invitation_cooldown", cooldown_days=14),
        headers=moderator,
    )

    assert resolved.status_code == 200, resolved.text
    (restriction,) = _group_actions(group_id)
    assert (restriction.action_type, restriction.restriction_kind) == (
        "restrict",
        "invitation_cooldown",
    )
    assert restriction.ends_at == restriction.starts_at + timedelta(days=14)
    cooldowns = resolved.json()["sender_history"]["cooldowns"]
    assert [(c["source"], c["active"]) for c in cooldowns] == [
        ("moderator", True),
        ("automated", False),
    ]


def test_no_violation_answers_every_reporter_without_a_measure(
    integration_client: TestClient,
) -> None:
    moderator = _headers(integration_client, Staff("moderator"))
    sender = seed_user()
    group_id, case_ids = _invitation_file(sender, reports=1)

    resolved = integration_client.post(
        f"{FILES}/{group_id}/resolution",
        json=_resolution(
            _template("invitation_file_no_violation_found"),
            decision="no_violation",
            rule_code=None,
            reason=None,
        ),
        headers=moderator,
    )

    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["decision"] == "no_violation"
    assert _group_actions(group_id) == []
    assert _row(ReportCaseModel, case_ids[0]).outcome == "no_violation_found"
