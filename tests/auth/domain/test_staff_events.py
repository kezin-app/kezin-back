from datetime import UTC, datetime
from uuid import uuid4

from app.common.contracts.auth_events import (
    AUTH_STAFF_EVENTS,
    STAFF_LOCKED,
    STAFF_SIGNED_IN,
)
from app.core.dependencies import MODULE_EVENTS
from app.modules.auth.domain.events import staff_locked_event, staff_signed_in_event

NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


def test_the_staff_events_are_declared_once_in_the_auth_events() -> None:
    declared = {(event.name, event.version) for event in MODULE_EVENTS["auth"]}

    assert {(STAFF_SIGNED_IN, 1), (STAFF_LOCKED, 1)} <= declared
    assert {(event.name, event.version) for event in AUTH_STAFF_EVENTS} == {
        ("auth.staff.signed_in", 1),
        ("auth.staff.locked", 1),
    }
    assert (
        len([event for event in MODULE_EVENTS["auth"] if event.name.startswith("auth.staff")]) == 2
    )


def test_signed_in_carries_the_contract_payload_and_nothing_else() -> None:
    user_id, session_id = uuid4(), uuid4()

    event = staff_signed_in_event(user_id=user_id, session_id=session_id, is_emergency=True, at=NOW)

    assert (event.name, event.version, event.aggregate_id) == ("auth.staff.signed_in", 1, user_id)
    assert event.payload == {
        "user_id": user_id,
        "session_id": session_id,
        "is_emergency": True,
        "at": NOW,
    }


def test_locked_carries_the_contract_payload_and_nothing_else() -> None:
    user_id = uuid4()

    event = staff_locked_event(user_id=user_id, locked_until=NOW, at=NOW)

    assert (event.name, event.version, event.aggregate_id) == ("auth.staff.locked", 1, user_id)
    assert event.payload == {"user_id": user_id, "locked_until": NOW, "at": NOW}
