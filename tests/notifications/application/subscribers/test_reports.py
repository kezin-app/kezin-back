import asyncio
from dataclasses import replace
from typing import Any, cast
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import EventEnvelope
from app.common.integrations.email import EmailMessage, EmailReceipt
from app.core.dependencies import build_event_registry, build_notification_deps
from app.modules.notifications.application.subscribers.reports import build_reports_subscribers
from app.modules.notifications.domain.enums import NotificationType, NotificationVariant
from tests.notifications.application.test_report_notice_mapper import (
    CASE,
    REPORTER,
    SUBJECT,
    _action,
    _automated,
    _created,
    _status,
)
from tests.notifications.application.use_cases._account_doubles import NOW, Pipeline

SESSION = cast(AsyncSession, object())


class RecordingEmail:
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> EmailReceipt:
        self.sent.append(message)
        return EmailReceipt(message_id="email-1")


def _subscribers(pipeline: Pipeline, email: RecordingEmail) -> dict[str, Any]:
    deps = replace(
        build_notification_deps(build_event_registry()), **pipeline.deps_overrides(), email=email
    )
    return {item.name: item for item in build_reports_subscribers(deps)}


def _event(name: str, version: int, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=NOW,
        aggregate_type=name.split(".")[1],
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=payload,
    )


def _handle(subscriber: str, event: EventEnvelope) -> tuple[Pipeline, RecordingEmail]:
    pipeline, email = Pipeline(), RecordingEmail()
    asyncio.run(_subscribers(pipeline, email)[subscriber].handle(event, SESSION))
    return pipeline, email


def test_the_reactions_have_stable_names_and_events() -> None:
    subscribers = _subscribers(Pipeline(), RecordingEmail())

    assert {(item.name, item.event_name, item.event_version) for item in subscribers.values()} == {
        ("notifications.notify_case_received", "reports.case.created", 1),
        ("notifications.notify_case_status", "reports.case.status_changed", 1),
        ("notifications.notify_moderation_decision", "reports.moderation_action.applied", 3),
        ("notifications.notify_moderation_reverted", "reports.moderation_action.reverted", 2),
        (
            "notifications.notify_automated_decision_applied",
            "reports.automated_decision.applied",
            1,
        ),
        ("notifications.notify_automated_decision_lifted", "reports.automated_decision.lifted", 2),
    }


def test_a_new_case_creates_n10_received() -> None:
    pipeline, _ = _handle(
        "notifications.notify_case_received", _event("reports.case.created", 1, _created())
    )

    [row] = pipeline.notifications.rows.values()
    assert (row.user_id, row.type, row.variant) == (
        REPORTER,
        NotificationType.CASE_UPDATE,
        NotificationVariant.RECEIVED,
    )
    assert row.target.request_id == CASE


def test_a_status_change_creates_n10_and_a_guest_complaint_sends_the_e_mail() -> None:
    pipeline, email = _handle(
        "notifications.notify_case_status", _event("reports.case.status_changed", 1, _status())
    )

    assert [row.variant for row in pipeline.notifications.rows.values()] == [
        NotificationVariant.ANSWERED
    ]
    assert email.sent == []
    guest = _status(
        kind="guest_complaint",
        reporter_user_id=None,
        reporter_email="guest@example.com",
        notify_subject_user_id=None,
    )

    pipeline, email = _handle(
        "notifications.notify_case_status", _event("reports.case.status_changed", 1, guest)
    )

    assert pipeline.notifications.rows == {}
    assert [message.to_address for message in email.sent] == ["guest@example.com"]


def test_an_applied_action_and_an_automated_decision_create_n11() -> None:
    action, _ = _handle(
        "notifications.notify_moderation_decision",
        _event("reports.moderation_action.applied", 3, _action()),
    )
    automated, _ = _handle(
        "notifications.notify_automated_decision_applied",
        _event("reports.automated_decision.applied", 1, _automated()),
    )
    lifted, _ = _handle(
        "notifications.notify_automated_decision_lifted",
        _event(
            "reports.automated_decision.lifted",
            2,
            {
                "automated_decision_id": str(uuid4()),
                "user_id": str(SUBJECT),
                "decision_type": "invitation_cooldown",
                "subject_id": str(uuid4()),
                "lift_reason": "moderator_lifted",
                "lifted_at": NOW.isoformat(),
            },
        ),
    )

    for pipeline, variant in (
        (action, NotificationVariant.APPLIED),
        (automated, NotificationVariant.APPLIED),
        (lifted, NotificationVariant.LIFTED),
    ):
        [row] = pipeline.notifications.rows.values()
        assert (row.user_id, row.type, row.variant) == (
            SUBJECT,
            NotificationType.DECISION_APPLIED,
            variant,
        )
        assert row.target.decision_id is not None


def test_an_action_that_restricts_nobody_creates_nothing() -> None:
    pipeline, _ = _handle(
        "notifications.notify_moderation_decision",
        _event("reports.moderation_action.applied", 3, _action(action_type="approve_event")),
    )

    assert pipeline.notifications.rows == {}
