import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import EventEnvelope
from app.core.dependencies import build_event_registry, build_notification_deps
from app.modules.notifications.application.subscribers.staff import build_staff_subscribers
from app.modules.notifications.domain.enums import StaffAlertType
from tests.notifications.application.use_cases._staff_doubles import (
    NOW,
    Accounts,
    Outbox,
    StaffAlerts,
    StaffCredentials,
    staff_state,
)

SESSION = cast(AsyncSession, object())


def _constant(reader: Any) -> Any:
    return lambda _session: reader


def _subscribers(alerts: StaffAlerts, outbox: Outbox, **readers: Any) -> dict[str, Any]:
    deps = replace(
        build_notification_deps(build_event_registry()),
        staff_alerts_for=lambda _session: alerts,
        outbox_for=lambda _session: outbox,
        clock=lambda: NOW,
        **{name: _constant(reader) for name, reader in readers.items()},
    )
    return {subscriber.event_name: subscriber for subscriber in build_staff_subscribers(deps)}


def _event(name: str, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=1,
        occurred_at=NOW,
        aggregate_type=name.split(".")[1],
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=payload,
    )


def test_the_four_reactions_have_stable_names_and_events() -> None:
    subscribers = _subscribers(StaffAlerts(), Outbox())

    assert {(event, item.name, item.event_version) for event, item in subscribers.items()} == {
        ("auth.staff.locked", "notifications.alert_staff_locked", 1),
        ("users.age_review.queued", "notifications.alert_age_review_queued", 1),
        ("incidents.incident.registered", "notifications.alert_incident_registered", 1),
        ("audits.emergency_action.recorded", "notifications.alert_emergency_activity", 1),
    }


def test_a_staff_lockout_alerts_admins_with_the_lock_end() -> None:
    alerts, outbox = StaffAlerts(), Outbox()
    locked_until = datetime(2026, 12, 5, 9, 15, tzinfo=UTC).isoformat()

    asyncio.run(
        _subscribers(alerts, outbox)["auth.staff.locked"].handle(
            _event(
                "auth.staff.locked",
                {"user_id": str(uuid4()), "locked_until": locked_until, "at": NOW.isoformat()},
            ),
            SESSION,
        )
    )

    [row] = alerts.rows.values()
    assert row.alert_type is StaffAlertType.STAFF_ACCOUNT_LOCKED
    assert row.roles == ("super_admin", "admin")
    assert (row.object_type, row.object_id) == ("staff_account", None)
    assert row.params == {"locked_until": locked_until}


def test_an_age_review_alerts_admins_and_moderators_keyed_by_the_review() -> None:
    alerts, outbox = StaffAlerts(), Outbox()
    review_id = uuid4()

    asyncio.run(
        _subscribers(alerts, outbox)["users.age_review.queued"].handle(
            _event(
                "users.age_review.queued",
                {"review_id": str(review_id), "created_at": NOW.isoformat()},
            ),
            SESSION,
        )
    )

    [row] = alerts.rows.values()
    assert row.alert_type is StaffAlertType.AGE_REVIEW_QUEUED
    assert row.roles == ("super_admin", "admin", "moderator")
    assert (row.object_type, row.object_id, row.params) == (None, review_id, {})


def test_a_registered_incident_alerts_admins_with_its_number() -> None:
    alerts, outbox = StaffAlerts(), Outbox()
    incident_id = uuid4()

    asyncio.run(
        _subscribers(alerts, outbox)["incidents.incident.registered"].handle(
            _event(
                "incidents.incident.registered",
                {
                    "incident_id": str(incident_id),
                    "incident_number": "INC-2026-003",
                    "discovered_at": NOW.isoformat(),
                    "authority_due_at": NOW.isoformat(),
                },
            ),
            SESSION,
        )
    )

    [row] = alerts.rows.values()
    assert row.alert_type is StaffAlertType.INCIDENT_REGISTERED
    assert row.roles == ("super_admin", "admin")
    assert (row.object_type, row.object_id) == ("incident", incident_id)
    assert row.params == {"incident_number": "INC-2026-003"}


def test_an_emergency_action_alerts_the_other_super_admins() -> None:
    alerts, outbox = StaffAlerts(), Outbox()
    actor, founder = uuid4(), uuid4()
    entry_id = uuid4()
    subscribers = _subscribers(
        alerts,
        outbox,
        accounts_for=Accounts(staff={"super_admin": [actor, founder]}),
        staff_credentials_for=StaffCredentials(
            {
                actor: staff_state("a@example.com", emergency=True),
                founder: staff_state("f@example.com"),
            }
        ),
    )

    asyncio.run(
        subscribers["audits.emergency_action.recorded"].handle(
            _event(
                "audits.emergency_action.recorded",
                {
                    "entry_id": str(entry_id),
                    "actor_id": str(actor),
                    "action": "users.user.suspend",
                    "object_type": "user",
                    "object_id": None,
                    "occurred_at": NOW.isoformat(),
                },
            ),
            SESSION,
        )
    )

    [row] = alerts.rows.values()
    assert row.alert_type is StaffAlertType.EMERGENCY_ADMIN_ACTIVITY
    assert (row.recipient_user_id, row.object_type, row.object_id) == (
        founder,
        "audit_entry",
        entry_id,
    )


def test_an_emergency_action_without_an_actor_alerts_every_non_emergency_super_admin() -> None:
    alerts, outbox = StaffAlerts(), Outbox()
    founder = uuid4()
    subscribers = _subscribers(
        alerts,
        outbox,
        accounts_for=Accounts(staff={"super_admin": [founder]}),
        staff_credentials_for=StaffCredentials({founder: staff_state("f@example.com")}),
    )

    asyncio.run(
        subscribers["audits.emergency_action.recorded"].handle(
            _event(
                "audits.emergency_action.recorded",
                {
                    "entry_id": str(uuid4()),
                    "actor_id": None,
                    "action": "users.user.suspend",
                    "object_type": "user",
                    "object_id": None,
                    "occurred_at": NOW.isoformat(),
                },
            ),
            SESSION,
        )
    )

    assert [row.recipient_user_id for row in alerts.rows.values()] == [founder]
