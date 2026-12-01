from uuid import uuid4

import pytest

from app.modules.audits.application.mappers.audit_event_mapper import (
    parse_staff_locked,
    parse_staff_signed_in,
    parse_system_moderation_action,
)

OUTBOX_ID = uuid4()


def _moderation(**changes: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "action_id": str(uuid4()),
        "case_id": str(uuid4()),
        "actor_kind": "system",
        "action_type": "hide_content",
        "target_type": "message",
        "target_id": str(uuid4()),
        "rule_code": "P19",
        "severity": "S2",
        "occurred_at": "2026-11-30T10:00:00+00:00",
    }
    payload.update(changes)
    return payload


def test_a_staff_sign_in_is_read_from_text_ids_and_times() -> None:
    user_id, session_id = uuid4(), uuid4()

    signed_in = parse_staff_signed_in(
        OUTBOX_ID,
        {
            "user_id": str(user_id),
            "session_id": str(session_id),
            "is_emergency": True,
            "at": "2026-11-30T10:00:00+00:00",
        },
    )

    assert (signed_in.user_id, signed_in.session_id, signed_in.is_emergency) == (
        user_id,
        session_id,
        True,
    )
    assert signed_in.at.isoformat() == "2026-11-30T10:00:00+00:00"


@pytest.mark.parametrize(
    "changes",
    [
        {"is_emergency": "yes"},
        {"at": "2026-11-30T10:00:00"},
        {"user_id": 7},
        {"session_id": None},
    ],
)
def test_a_malformed_sign_in_raises_so_the_delivery_is_retried(changes: dict[str, object]) -> None:
    payload: dict[str, object] = {
        "user_id": str(uuid4()),
        "session_id": str(uuid4()),
        "is_emergency": False,
        "at": "2026-11-30T10:00:00+00:00",
    }
    payload.update(changes)

    with pytest.raises((ValueError, KeyError, TypeError)):
        parse_staff_signed_in(OUTBOX_ID, payload)


def test_a_lockout_is_read_with_its_end_time() -> None:
    user_id = uuid4()

    locked = parse_staff_locked(
        OUTBOX_ID,
        {
            "user_id": str(user_id),
            "locked_until": "2026-11-30T10:15:00+00:00",
            "at": "2026-11-30T10:00:00+00:00",
        },
    )

    assert locked.user_id == user_id
    assert locked.locked_until.isoformat() == "2026-11-30T10:15:00+00:00"


def test_a_system_action_keeps_the_fields_of_its_entry() -> None:
    payload = _moderation()

    action = parse_system_moderation_action(OUTBOX_ID, payload)

    assert action is not None
    assert str(action.action_id) == payload["action_id"]
    assert str(action.case_id) == payload["case_id"]
    assert (action.action_type, action.target_type, action.rule_code, action.severity) == (
        "hide_content",
        "message",
        "P19",
        "S2",
    )


def test_a_system_action_may_have_no_case_and_no_rule() -> None:
    action = parse_system_moderation_action(OUTBOX_ID, _moderation(case_id=None, rule_code=None))

    assert action is not None and action.case_id is None and action.rule_code is None


def test_a_staff_action_is_ignored_without_reading_its_other_fields() -> None:
    assert parse_system_moderation_action(OUTBOX_ID, {"actor_kind": "staff"}) is None


@pytest.mark.parametrize("changes", [{"actor_kind": "bot"}, {"severity": None}, {"target_id": 1}])
def test_a_malformed_system_action_raises_so_the_delivery_is_retried(
    changes: dict[str, object],
) -> None:
    with pytest.raises((ValueError, KeyError, TypeError)):
        parse_system_moderation_action(OUTBOX_ID, _moderation(**changes))
