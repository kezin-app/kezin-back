import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.common.contracts import auth_events, reports_events
from app.common.events.envelope import EventEnvelope
from app.modules.audits.application import subscribers
from tests.audits.application.test_record_consumed_entries import FakeAccounts, FakeAudit

SESSION: Any = object()


def _envelope(name: str, version: int, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=datetime.now(UTC),
        aggregate_type=name.split(".")[1],
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=payload,
    )


def test_each_subscriber_listens_to_its_event_under_a_stable_name() -> None:
    audit: Any = FakeAudit()
    built = [
        subscribers.record_staff_sign_in_subscriber(audit, lambda _s: FakeAccounts("admin")),  # type: ignore[arg-type,return-value]
        subscribers.record_staff_lockout_subscriber(audit),
        subscribers.record_system_moderation_action_subscriber(audit),
    ]

    assert [(s.name, s.event_name, s.event_version) for s in built] == [
        (
            "audits.record_staff_sign_in",
            auth_events.STAFF_SIGNED_IN,
            auth_events.STAFF_SIGNED_IN_VERSION,
        ),
        (
            "audits.record_staff_lockout",
            auth_events.STAFF_LOCKED,
            auth_events.STAFF_LOCKED_VERSION,
        ),
        (
            "audits.record_system_moderation_action",
            reports_events.MODERATION_ACTION_APPLIED,
            reports_events.MODERATION_ACTION_APPLIED_VERSION,
        ),
    ]


def test_a_staff_moderation_action_writes_no_entry() -> None:
    audit = FakeAudit()
    subscriber = subscribers.record_system_moderation_action_subscriber(audit)  # type: ignore[arg-type]
    event = _envelope(
        reports_events.MODERATION_ACTION_APPLIED, 3, {"actor_kind": "staff", "action_id": "x"}
    )

    asyncio.run(subscriber.handle(event, SESSION))

    assert audit.actions == []


def test_a_system_moderation_action_writes_one_entry_with_the_outbox_id() -> None:
    audit = FakeAudit()
    subscriber = subscribers.record_system_moderation_action_subscriber(audit)  # type: ignore[arg-type]
    action_id = uuid4()
    event = _envelope(
        reports_events.MODERATION_ACTION_APPLIED,
        3,
        {
            "action_id": str(action_id),
            "case_id": None,
            "actor_kind": "system",
            "action_type": "hide_content",
            "target_type": "event",
            "target_id": str(uuid4()),
            "rule_code": "P3",
            "severity": "S1",
            "occurred_at": "2026-11-30T10:00:00+00:00",
        },
    )

    asyncio.run(subscriber.handle(event, SESSION))

    [(_, entry)] = audit.actions
    assert entry.object_id == action_id
    assert entry.details["outbox_id"] == event.outbox_id
    assert isinstance(entry.details["outbox_id"], UUID)
