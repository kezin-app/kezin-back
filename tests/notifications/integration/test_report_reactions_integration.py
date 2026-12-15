"""Report, decision and complaint reactions with the real reports producer and the real worker
(story 20-10; BRQ-10 R1, R7, A10, AC11, AC14; BRQ-11 S4, S5, A1, R2; BRQ-07 A6; BRQ-02 S3;
`notifications.md` §2, §6.2).

Every event here comes from reports: the report API, the staff action, reply and invitation-file
endpoints, the close job and the automated-decision service. The worker is the composition
root's; only the push vendor and the e-mail vendor are replaced by recorders. Nothing here writes
an event payload by hand.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.integrations.email import EmailMessage, EmailReceipt
from app.core import dependencies
from app.core.dependencies import get_automated_decision_service
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationModel,
)
from app.modules.reports.application.jobs import CLOSE_ANSWERED_CASES_JOB_NAME
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseModel,
    ReportReplyTemplateModel,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.auth.staff_harness import Staff
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import auth_headers, run_db_operation
from tests.notifications.integration.test_account_reactions_integration import (
    RecordingPush,
    _notifications,
    _run_worker,
)
from tests.reports.integration.reports_support import (
    answer_case,
    record_reliability_decision,
    seed_case,
    seed_user,
)
from tests.reports.integration.test_admin_report_files_api_integration import (
    _invitation_file,
    _resolution,
)
from tests.users.fakes import DataExportStorageFake

pytestmark = pytest.mark.integration

REPORTS = "/v1/reports"
CASES = "/v1/admin/reports/cases"
ACTIONS = "/v1/admin/reports/actions"
FILES = "/v1/admin/reports/invitation-files"
CENTER = "/v1/notifications"
GUEST_ADDRESS = "guest-complainant@example.com"


class RecordingEmail:
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> EmailReceipt:
        self.sent.append(message)
        return EmailReceipt(message_id=f"email-{len(self.sent)}")


@pytest.fixture(autouse=True)
def storage(monkeypatch: pytest.MonkeyPatch) -> DataExportStorageFake:
    fake = DataExportStorageFake()
    monkeypatch.setattr(dependencies, "get_worker_object_storage", lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def push(monkeypatch: pytest.MonkeyPatch) -> RecordingPush:
    recorder = RecordingPush()
    monkeypatch.setattr(dependencies, "get_push_provider", lambda: recorder)
    return recorder


@pytest.fixture(autouse=True)
def email(monkeypatch: pytest.MonkeyPatch) -> RecordingEmail:
    recorder = RecordingEmail()
    monkeypatch.setattr(dependencies, "get_email_provider", lambda: recorder)
    return recorder


def _staff_headers(client: TestClient, role: str) -> dict[str, str]:
    response = Staff(role).sign_in(client)  # type: ignore[arg-type]
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _template(code: str) -> str:
    async def read(session: AsyncSession) -> UUID:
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


def _action(case_id: UUID | None, target_id: UUID, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "case_id": None if case_id is None else str(case_id),
        "action_type": "warn",
        "target_type": "user",
        "target_id": str(target_id),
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
    }
    body.update(overrides)
    return body


def _rows(user_id: UUID, notification_type: str) -> list[NotificationModel]:
    return [row for row in _notifications(user_id) if row.type == notification_type]


def _variants(user_id: UUID, notification_type: str) -> list[str | None]:
    return [row.variant for row in _rows(user_id, notification_type)]


def test_a_report_and_its_reply_reach_the_reporter_and_the_measure_reaches_the_subject_only(
    integration_client: TestClient, integration_settings: Any, push: RecordingPush
) -> None:
    reporter = new_user(integration_client, integration_settings)
    subject = new_user(integration_client, integration_settings)
    filed = integration_client.post(
        REPORTS,
        json={
            "target_type": "user",
            "target_id": str(subject.id),
            "category": "r6",
            "description": "This person keeps writing to me after I asked them to stop.",
            "evidence_media_ids": [],
            "happened_offline": False,
            "offline_date": None,
            "contact_allowed": True,
            "is_depicted_person": False,
        },
        headers={**headers_for(reporter), "Idempotency-Key": str(uuid4())},
    )
    assert filed.status_code == 201, filed.text
    case_id = UUID(filed.json()["case_id"])
    case_number = filed.json()["case_number"]

    _run_worker(integration_settings)

    [received] = _rows(reporter.id, "case_update")
    assert (received.variant, received.target_type, received.target_request_id) == (
        "received",
        "request",
        case_id,
    )
    assert received.params == {"case_number": case_number}
    assert received.delivery_status == "not_delivered"
    assert _notifications(subject.id) == []

    moderator = _staff_headers(integration_client, "moderator")
    warned = integration_client.post(ACTIONS, json=_action(case_id, subject.id), headers=moderator)
    assert warned.status_code == 201, warned.text
    action_id = UUID(warned.json()["moderation_action_id"])
    replied = integration_client.post(
        f"{CASES}/{case_id}/reply",
        json={
            "outcome": "action_taken",
            "template_id": _template("report_reply_action_taken"),
            "reply_text": "Thank you for your report. We reviewed it and took action.",
            "apply_to_group": False,
            "is_bad_faith": False,
        },
        headers=moderator,
    )
    assert replied.status_code == 200, replied.text

    _run_worker(integration_settings)

    assert _variants(reporter.id, "case_update") == ["received", "answered"]
    assert _rows(reporter.id, "decision_applied") == []
    [decision] = _rows(subject.id, "decision_applied")
    assert (decision.variant, decision.target_type, decision.target_decision_id) == (
        "applied",
        "decision",
        action_id,
    )
    assert set(decision.params) == {"rule_code", "appeal_until"}
    assert decision.params["rule_code"] == "P7"
    assert _rows(subject.id, "case_update") == []
    assert decision.delivery_status == "not_delivered"
    assert push.sent == []
    stored = " ".join(str(row.params) for row in _notifications(subject.id))
    assert str(reporter.id) not in stored and case_number not in stored

    center = integration_client.get(CENTER, headers=headers_for(subject)).json()
    [item] = center["items"]
    assert item["type"] == "decision_applied"
    assert "P7" in item["message"]
    assert item["target"]["decision_id"] == str(action_id)
    assert item["target"]["type"] == "decision"


def test_a_closed_case_tells_its_reporter_the_status_changed(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=reporter.id, severity="s3")
    now = datetime.now(UTC)
    answer_case(
        case_id,
        replied_at=now - timedelta(days=15),
        appeal_until=now - timedelta(days=1),
    )

    _run_worker(integration_settings, job=CLOSE_ANSWERED_CASES_JOB_NAME)

    [item] = _rows(reporter.id, "case_update")
    assert (item.variant, item.target_request_id) == ("status_changed", case_id)
    stored = _case_number(case_id)
    assert item.params == {"case_number": stored}


def test_a_suspension_reaches_the_suspended_account(
    integration_client: TestClient, integration_settings: Any
) -> None:
    subject = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=seed_user(), target_owner_user_id=subject.id)
    moderator = _staff_headers(integration_client, "moderator")

    created = integration_client.post(
        ACTIONS,
        json=_action(case_id, subject.id, action_type="suspend", duration_days=14, severity="s2"),
        headers=moderator,
    )
    assert created.status_code == 201, created.text
    action_id = UUID(created.json()["moderation_action_id"])
    _run_worker(integration_settings)

    assert _user_status(subject.id) == "suspended"
    [decision] = _rows(subject.id, "decision_applied")
    assert (decision.variant, decision.target_decision_id) == ("applied", action_id)
    assert set(decision.params) == {"rule_code", "ends_at", "appeal_until"}


def test_a_restore_tells_the_user_the_suspension_was_lifted(
    integration_client: TestClient, integration_settings: Any
) -> None:
    subject = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=seed_user(), target_owner_user_id=subject.id)
    moderator = _staff_headers(integration_client, "moderator")
    created = integration_client.post(
        ACTIONS,
        json=_action(case_id, subject.id, action_type="suspend", duration_days=14, severity="s2"),
        headers=moderator,
    )
    assert created.status_code == 201, created.text
    action_id = UUID(created.json()["moderation_action_id"])
    _run_worker(integration_settings)

    restored = integration_client.post(
        ACTIONS,
        json=_action(case_id, subject.id, action_type="restore", reverts_action_id=str(action_id)),
        headers=moderator,
    )
    assert restored.status_code == 201, restored.text
    _run_worker(integration_settings)

    assert _user_status(subject.id) == "active"
    assert _variants(subject.id, "decision_applied") == ["applied", "lifted"]
    lifted = _rows(subject.id, "decision_applied")[1]
    assert (lifted.target_decision_id, lifted.params) == (action_id, {})


def test_cancelling_a_ban_that_has_not_started_tells_the_user_nothing(
    integration_client: TestClient, integration_settings: Any, push: RecordingPush
) -> None:
    subject = new_user(integration_client, integration_settings)
    case_id = seed_case(
        reporter_user_id=seed_user(),
        target_owner_user_id=subject.id,
        severity="s2",
        triaged_at=datetime.now(UTC),
    )
    moderator = _staff_headers(integration_client, "moderator")
    created = integration_client.post(
        ACTIONS,
        json=_action(case_id, subject.id, action_type="ban"),
        headers=moderator,
    )
    assert created.status_code == 201, created.text
    action_id = UUID(created.json()["moderation_action_id"])
    _run_worker(integration_settings)

    restored = integration_client.post(
        ACTIONS,
        json=_action(case_id, subject.id, action_type="restore", reverts_action_id=str(action_id)),
        headers=moderator,
    )
    assert restored.status_code == 201, restored.text
    _run_worker(integration_settings)

    assert _user_status(subject.id) == "active"
    assert _rows(subject.id, "decision_applied") == []
    assert push.sent == []


def test_an_invitation_file_decision_tells_the_sender_the_measure_and_the_reporters_the_reply(
    integration_client: TestClient, integration_settings: Any
) -> None:
    sender = seed_user()
    group_id, case_ids = _invitation_file(sender)
    reporters = [_reporter_of(case_id) for case_id in case_ids]
    moderator = _staff_headers(integration_client, "moderator")

    resolved = integration_client.post(
        f"{FILES}/{group_id}/resolution",
        json=_resolution(_template("invitation_file_action_taken")),
        headers=moderator,
    )
    assert resolved.status_code == 200, resolved.text

    _run_worker(integration_settings)

    assert _notifications(sender) == [] or _variants(sender, "case_update") == []
    [measure] = _rows(sender, "decision_applied")
    assert (measure.variant, measure.params["rule_code"]) == ("applied", "P12")
    for reporter in reporters:
        assert _variants(reporter, "case_update") == ["answered"]
    # AC14: the sender's item names neither the reporters nor the invitations reported.
    text = str(measure.params) + str(measure.target_request_id)
    for case_id in case_ids:
        assert str(case_id) not in text
    assert all(str(reporter) not in text for reporter in reporters)


def test_an_automated_decision_and_its_lift_reach_the_user(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)
    decision_id = record_reliability_decision(user.id)
    _run_worker(integration_settings)

    [applied] = _rows(user.id, "decision_applied")
    assert (applied.variant, applied.target_type, applied.target_decision_id) == (
        "applied",
        "decision",
        decision_id,
    )

    service = get_automated_decision_service()

    async def recover(session: AsyncSession) -> None:
        await service.report_metric_recovered(session, decision_id, 60, datetime.now(UTC))
        await session.commit()

    run_db_operation(recover)
    _run_worker(integration_settings)

    assert _variants(user.id, "decision_applied") == ["applied", "lifted"]
    lifted = _rows(user.id, "decision_applied")[1]
    assert (lifted.target_decision_id, lifted.params) == (decision_id, {})


def test_a_guest_complaint_reply_is_e_mailed_with_the_case_number_and_never_logged(
    integration_client: TestClient,
    integration_settings: Any,
    email: RecordingEmail,
    caplog: pytest.LogCaptureFixture,
) -> None:
    moderator = _staff_headers(integration_client, "moderator")
    registered = integration_client.post(
        CASES,
        json={
            "kind": "guest_complaint",
            "reporter_email": GUEST_ADDRESS,
            "received_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
            "target_type": "platform",
            "target_id": None,
            "category": "r16",
            "description": "The guest wrote that the app shows a wrong page.",
        },
        headers=moderator,
    )
    assert registered.status_code == 201, registered.text
    case_id = UUID(registered.json()["case_id"])
    replied = integration_client.post(
        f"{CASES}/{case_id}/reply",
        json={
            "outcome": "no_violation_found",
            "template_id": _template("guest_reply_no_violation_found"),
            "reply_text": "Thank you for writing to us. We reviewed the page and fixed it.",
            "apply_to_group": False,
            "is_bad_faith": False,
        },
        headers=moderator,
    )
    assert replied.status_code == 200, replied.text

    with caplog.at_level(logging.DEBUG):
        _run_worker(integration_settings)

    [message] = email.sent
    assert message.to_address == GUEST_ADDRESS
    assert _case_number(case_id) in message.body
    assert GUEST_ADDRESS not in caplog.text
    assert _all_notification_rows() == 0


def _case_number(case_id: UUID) -> str:
    async def read(session: AsyncSession) -> str:
        return (
            await session.execute(
                select(ReportCaseModel.case_number).where(ReportCaseModel.id == case_id)
            )
        ).scalar_one()

    return run_db_operation(read)


def _reporter_of(case_id: UUID) -> UUID:
    async def read(session: AsyncSession) -> UUID:
        return (
            await session.execute(
                select(ReportCaseModel.reporter_user_id).where(ReportCaseModel.id == case_id)
            )
        ).scalar_one()

    return run_db_operation(read)


def _user_status(user_id: UUID) -> str:
    async def read(session: AsyncSession) -> str:
        return (
            await session.execute(select(UserModel.status).where(UserModel.id == user_id))
        ).scalar_one()

    return run_db_operation(read)


def _all_notification_rows() -> int:
    async def read(session: AsyncSession) -> int:
        return len(list((await session.execute(select(NotificationModel.id))).scalars()))

    return run_db_operation(read)
