"""The report, appeal and moderation decision projection over PostgreSQL (CAP-6; BRQ-11
S2.1-S2.3, S4.2, A8, A10, AC11-AC13; BRQ-02 S8.5, A16; Decisions R2, R6, R7). Subscribers are
called with envelopes shaped as the reports payloads (reports.md §6.1); the API reads the rows."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.common.contracts import reports_events as reports
from app.common.events.envelope import EventEnvelope
from app.core.dependencies import event_reader_for
from app.modules.requests.application.subscribers import reports_subscribers
from app.modules.requests.infrastructure.persistence.sqlalchemy_models import (
    RequestModel,
    RequestTimelineEntryModel,
)
from app.modules.requests.infrastructure.persistence.sqlalchemy_request_projection_repository import (  # noqa: E501
    SqlAlchemyRequestProjectionRepository,
)
from app.modules.users.public.account_reader import UsersAccountReader
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

T0 = datetime.now(UTC).replace(microsecond=0)


def _at(minutes: int) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat()


def _deliver(
    name: str, payload: dict[str, Any], *, seq: int, outbox_id: UUID | None = None
) -> UUID:
    subscriber = next(
        s
        for s in reports_subscribers(
            SqlAlchemyRequestProjectionRepository, UsersAccountReader, event_reader_for
        )
        if s.event_name == name
    )
    envelope = EventEnvelope(
        outbox_id=outbox_id or uuid4(),
        name=name,
        version=subscriber.event_version,
        occurred_at=T0,
        aggregate_type="reports",
        aggregate_id=uuid4(),
        aggregate_seq=seq,
        payload={k: (str(v) if isinstance(v, UUID) else v) for k, v in payload.items()},
    )

    async def run(session: Any) -> None:
        await subscriber.handle(envelope, session)
        await session.commit()

    run_db_operation(run)
    return envelope.outbox_id


def _case(case_id: UUID, reporter: UUID | None, kind: str, **extra: Any) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "case_number": "KZ-2026-000777",
        "kind": kind,
        "source": "app",
        "reporter_user_id": reporter,
        "target_type": "event",
        "target_id": uuid4(),
        "target_owner_user_id": uuid4(),
        "target_title": "Board games night",
        "category": "r1",
        "severity": None,
        "status": "received",
        "created_at": _at(0),
        "due_at": _at(60 * 24),
        "review_due_at": None,
        "appeal_subject_type": None,
        "appeal_subject_id": None,
        **extra,
    }


def _changed(case_id: UUID, reporter: UUID, kind: str, status: str, **extra: Any) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "case_number": "KZ-2026-000777",
        "kind": kind,
        "reporter_user_id": reporter,
        "reporter_email": None,
        "previous_status": "received",
        "status": status,
        "outcome": None,
        "appeal_outcome": None,
        "appeal_until": None,
        "notify_subject_user_id": reporter,
        "occurred_at": _at(5),
        **extra,
    }


def _row(request_id: UUID) -> RequestModel | None:
    async def read(session: Any) -> RequestModel | None:
        return (
            await session.execute(select(RequestModel).where(RequestModel.id == request_id))
        ).scalar_one_or_none()

    return run_db_operation(read)


def _timeline(request_id: UUID) -> list[tuple[str, str | None]]:
    async def read(session: Any) -> list[tuple[str, str | None]]:
        result = await session.execute(
            select(RequestTimelineEntryModel.status_detail, RequestTimelineEntryModel.note_code)
            .where(RequestTimelineEntryModel.request_id == request_id)
            .order_by(RequestTimelineEntryModel.occurred_at, RequestTimelineEntryModel.id)
        )
        return [(detail, note) for detail, note in result.all()]

    return run_db_operation(read)


def test_a_report_row_names_its_target_and_category_and_an_appeal_row_does_not(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = new_user(integration_client, integration_settings)
    report_id, appeal_id = uuid4(), uuid4()
    _deliver(
        reports.CASE_CREATED,
        _case(report_id, me.id, "report", target_type="message", category="r11"),
        seq=1,
    )
    _deliver(
        reports.CASE_CREATED,
        _case(appeal_id, me.id, "appeal", target_type="platform", category="r15"),
        seq=1,
    )
    # A later status change keeps what the creation stored.
    _deliver(
        reports.CASE_STATUS_CHANGED,
        _changed(report_id, me.id, "report", "triaged", occurred_at=_at(3)),
        seq=2,
    )

    listed = integration_client.get("/v1/requests", headers=headers_for(me)).json()["items"]
    detail = integration_client.get(f"/v1/requests/{report_id}", headers=headers_for(me)).json()

    subjects = {item["request_id"]: item["subject"] for item in listed}
    assert subjects[str(report_id)]["target_type"] == "message"
    assert subjects[str(report_id)]["category"] == {"code": "r11", "label": "Spam"}
    assert subjects[str(appeal_id)]["target_type"] is None
    assert subjects[str(appeal_id)]["category"] is None
    assert detail["subject"]["target_type"] == "message"
    assert detail["subject"]["category"] == {"code": "r11", "label": "Spam"}


def test_a_report_is_answered_with_open_reply_and_appeal_and_ignored_cases_make_no_row(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = new_user(integration_client, integration_settings)
    case_id = uuid4()
    _deliver(reports.CASE_CREATED, _case(case_id, me.id, "report"), seq=1)
    _deliver(
        reports.CASE_STATUS_CHANGED,
        _changed(case_id, me.id, "report", "triaged", occurred_at=_at(3)),
        seq=2,
    )
    appeal_until = (datetime.now(UTC) + timedelta(days=14)).replace(microsecond=0)
    answered = _deliver(
        reports.CASE_STATUS_CHANGED,
        _changed(
            case_id,
            me.id,
            "report",
            "answered",
            outcome="no_violation_found",
            appeal_until=appeal_until.isoformat(),
        ),
        seq=3,
    )
    # A replay changes nothing.
    _deliver(
        reports.CASE_STATUS_CHANGED,
        _changed(case_id, me.id, "report", "answered", outcome="no_violation_found"),
        seq=3,
        outbox_id=answered,
    )

    response = integration_client.get(f"/v1/requests/{case_id}", headers=headers_for(me))
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["type"], body["status"], body["status_detail"]) == ("report", "done", "answered")
    assert body["subject"]["label"] == "KZ-2026-000777"
    assert body["reply_outcome"] == "no_violation_found"
    assert [a["kind"] for a in body["actions"]] == ["open_reply", "appeal"]
    assert [e["status_detail"] for e in body["timeline"]] == ["received", "in_review", "answered"]

    for ignored in (
        _case(uuid4(), me.id, "guest_complaint"),
        _case(uuid4(), me.id, "event_review"),
        _case(uuid4(), None, "staff_report"),
        _case(uuid4(), None, "report"),
        _case(uuid4(), me.id, "mystery"),
    ):
        _deliver(reports.CASE_CREATED, ignored, seq=1)
        assert _row(ignored["case_id"]) is None


def test_a_decision_is_appealed_upheld_and_a_restore_cannot_reopen_it(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = new_user(integration_client, integration_settings)
    action_id, appeal_id = uuid4(), uuid4()
    appeal_until = (datetime.now(UTC) + timedelta(days=14)).replace(microsecond=0)
    applied = {
        "action_id": action_id,
        "case_id": uuid4(),
        "group_id": None,
        "actor_kind": "staff",
        "action_type": "restrict",
        "restriction_kind": "organizing",
        "target_type": "user",
        "target_id": me.id,
        "subject_user_id": me.id,
        "expected_target_state": None,
        "review_round": 1,
        "rule_code": "r3",
        "severity": "high",
        "is_interim": False,
        "is_suspected_minor": False,
        "starts_at": _at(0),
        "ends_at": None,
        "appeal_until": appeal_until.isoformat(),
        "occurred_at": _at(0),
    }
    _deliver(reports.MODERATION_ACTION_APPLIED, applied, seq=1)
    # An action without an appeal window is not a request.
    silent = {**applied, "action_id": uuid4(), "appeal_until": None}
    _deliver(reports.MODERATION_ACTION_APPLIED, silent, seq=1)
    assert _row(silent["action_id"]) is None

    decision = integration_client.get(f"/v1/requests/{action_id}", headers=headers_for(me)).json()
    assert (decision["type"], decision["status_detail"]) == ("moderation_decision", "applied")
    assert decision["subject"]["label"] == "Account"
    assert [a["kind"] for a in decision["actions"]] == ["appeal"]

    created = _deliver(
        reports.CASE_CREATED,
        _case(
            appeal_id,
            me.id,
            "appeal",
            target_type="platform",
            target_title="",
            appeal_subject_type="moderation_decision",
            appeal_subject_id=action_id,
            created_at=_at(1),
        ),
        seq=1,
    )
    # Replaying the appeal's creation writes nothing to either row.
    _deliver(
        reports.CASE_CREATED,
        _case(
            appeal_id,
            me.id,
            "appeal",
            appeal_subject_type="moderation_decision",
            appeal_subject_id=action_id,
            created_at=_at(1),
        ),
        seq=1,
        outbox_id=created,
    )
    assert (_row(action_id).status_detail, _row(appeal_id).status_detail) == (  # type: ignore[union-attr]
        "appealed",
        "under_review",
    )
    assert _row(appeal_id).decision_id == action_id  # type: ignore[union-attr]

    _deliver(
        reports.CASE_STATUS_CHANGED,
        _changed(appeal_id, me.id, "appeal", "answered", appeal_outcome="upheld"),
        seq=2,
    )
    _deliver(
        reports.MODERATION_ACTION_REVERTED,
        {
            "action_id": uuid4(),
            "reverted_action_id": action_id,
            "reverted_action_type": "restrict",
            "restriction_kind": "organizing",
            "target_type": "user",
            "target_id": me.id,
            "subject_user_id": me.id,
            "lift_reason": "appeal_upheld",
            "occurred_at": _at(6),
        },
        seq=1,
    )

    appeal = _row(appeal_id)
    assert (appeal.status, appeal.status_detail) == ("approved", "upheld")  # type: ignore[union-attr]
    assert _row(action_id).status_detail == "upheld"  # type: ignore[union-attr]
    assert [d for d, _ in _timeline(action_id)] == ["applied", "appealed", "upheld"]


def test_a_restore_lifts_a_decision_and_a_lifted_automated_decision_notes_its_appeal(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = new_user(integration_client, integration_settings)
    action_id, automated_id, appeal_id = uuid4(), uuid4(), uuid4()
    _deliver(
        reports.MODERATION_ACTION_APPLIED,
        {
            "action_id": action_id,
            "case_id": None,
            "target_type": "event",
            "target_id": uuid4(),
            "subject_user_id": me.id,
            "rule_code": "r2",
            "appeal_until": _at(60 * 24 * 14),
            "occurred_at": _at(0),
        },
        seq=1,
    )
    _deliver(
        reports.MODERATION_ACTION_REVERTED,
        {
            "action_id": uuid4(),
            "reverted_action_id": action_id,
            "subject_user_id": me.id,
            "lift_reason": "moderator_lifted",
            "occurred_at": _at(1),
        },
        seq=1,
    )
    lifted = _row(action_id)
    assert (lifted.subject_kind, lifted.status_detail) == ("event", "lifted")  # type: ignore[union-attr]
    assert _timeline(action_id)[-1] == ("lifted", "moderator_lifted")

    _deliver(
        reports.CASE_CREATED,
        _case(
            appeal_id,
            me.id,
            "appeal",
            appeal_subject_type="automated_decision",
            appeal_subject_id=automated_id,
        ),
        seq=1,
    )
    _deliver(
        reports.AUTOMATED_DECISION_LIFTED,
        {
            "automated_decision_id": automated_id,
            "user_id": me.id,
            "decision_type": "invitation_cooldown",
            "subject_id": None,
            "lift_reason": "metric_recovered",
            "lifted_at": _at(2),
        },
        seq=2,
    )
    assert _row(appeal_id).status_detail == "under_review"  # type: ignore[union-attr]
    assert _timeline(appeal_id) == [("under_review", None), ("under_review", "metric_recovered")]
    detail = integration_client.get(f"/v1/requests/{appeal_id}", headers=headers_for(me)).json()
    assert detail["timeline"][-1]["note"] == "Lifted automatically"
