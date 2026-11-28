from typing import Any
from uuid import uuid4

import pytest

from app.modules.users.application.mappers.moderation_event_mapper import (
    parse_age_check,
    parse_moderation_action_applied,
    parse_moderation_action_ended,
    parse_moderation_action_reverted,
)

ACTION, CASE, TARGET = str(uuid4()), str(uuid4()), str(uuid4())


def _applied(**changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action_id": ACTION,
        "case_id": CASE,
        "action_type": "suspend",
        "target_type": "user",
        "target_id": TARGET,
        "rule_code": "P19",
        "is_suspected_minor": False,
        "starts_at": "2026-11-28T10:00:00+00:00",
        "ends_at": "2026-12-05T10:00:00Z",
        "occurred_at": "2026-11-28T10:00:00+00:00",
    }
    payload.update(changes)
    return payload


def test_an_applied_payload_is_parsed_from_json_text() -> None:
    action = parse_moderation_action_applied(_applied())

    assert (str(action.action_id), str(action.case_id), str(action.target_id)) == (
        ACTION,
        CASE,
        TARGET,
    )
    assert action.ends_at is not None and action.ends_at.utcoffset() is not None
    assert action.rule_code == "P19"


def test_nullable_applied_fields_may_be_null() -> None:
    action = parse_moderation_action_applied(_applied(case_id=None, rule_code=None, ends_at=None))

    assert (action.case_id, action.rule_code, action.ends_at) == (None, None, None)


@pytest.mark.parametrize(
    "changes",
    [
        {"action_id": 5},
        {"starts_at": "2026-11-28T10:00:00"},
        {"is_suspected_minor": "yes"},
        {"rule_code": 19},
        {"target_id": "not-a-uuid"},
    ],
)
def test_a_malformed_applied_payload_raises(changes: dict[str, Any]) -> None:
    with pytest.raises((KeyError, ValueError)):
        parse_moderation_action_applied(_applied(**changes))


def test_a_missing_applied_field_raises() -> None:
    payload = _applied()
    del payload["action_type"]

    with pytest.raises(KeyError):
        parse_moderation_action_applied(payload)


def test_reverted_releases_the_reverted_action_and_ended_the_action() -> None:
    reverted_id = str(uuid4())

    reverted = parse_moderation_action_reverted(
        {
            "action_id": ACTION,
            "reverted_action_id": reverted_id,
            "target_type": "user",
            "target_id": TARGET,
        }
    )
    ended = parse_moderation_action_ended(
        {"action_id": ACTION, "target_type": "user", "target_id": TARGET}
    )

    assert (str(reverted.source_ref), str(ended.source_ref)) == (reverted_id, ACTION)
    assert str(ended.target_id) == TARGET


def test_an_age_check_names_the_action_and_the_user() -> None:
    decision = parse_age_check({"action_id": ACTION, "user_id": TARGET})

    assert (str(decision.action_id), str(decision.user_id)) == (ACTION, TARGET)


@pytest.mark.parametrize(
    "changes",
    [
        {"action_type": "warn"},
        {"action_type": "restrict"},
        {"target_type": "event"},
    ],
)
def test_an_ignorable_applied_action_is_not_parsed_beyond_its_types(
    changes: dict[str, Any],
) -> None:
    odd = _applied(**changes, action_id="odd", starts_at=7, target_id=None, is_suspected_minor=3)

    assert parse_moderation_action_applied(odd) is None


@pytest.mark.parametrize("parse", [parse_moderation_action_reverted, parse_moderation_action_ended])
def test_a_release_for_another_target_is_not_parsed_beyond_its_type(parse: Any) -> None:
    assert parse({"target_type": "event", "action_id": 1, "target_id": "odd"}) is None


@pytest.mark.parametrize("parse", [parse_moderation_action_reverted, parse_moderation_action_ended])
@pytest.mark.parametrize(
    "payload",
    [
        {"action_id": ACTION, "reverted_action_id": ACTION},
        {"action_id": ACTION, "reverted_action_id": ACTION, "target_type": 5, "target_id": TARGET},
        {
            "action_id": ACTION,
            "reverted_action_id": ACTION,
            "target_type": "user",
            "target_id": "x",
        },
        {"action_id": 7, "reverted_action_id": 7, "target_type": "user", "target_id": TARGET},
    ],
)
def test_a_malformed_release_payload_raises(parse: Any, payload: dict[str, Any]) -> None:
    with pytest.raises((KeyError, ValueError)):
        parse(payload)


@pytest.mark.parametrize(
    "payload",
    [
        {"action_id": ACTION},
        {"user_id": TARGET},
        {"action_id": 5, "user_id": TARGET},
        {"action_id": ACTION, "user_id": "not-a-uuid"},
        {"action_id": ACTION, "user_id": None},
    ],
)
def test_a_malformed_age_check_payload_raises(payload: dict[str, Any]) -> None:
    with pytest.raises((KeyError, ValueError)):
        parse_age_check(payload)


def test_an_applied_action_with_a_non_string_type_or_naive_time_raises() -> None:
    with pytest.raises(ValueError):
        parse_moderation_action_applied(_applied(target_type=5))
    with pytest.raises(ValueError):
        parse_moderation_action_applied(_applied(occurred_at="2026-11-28T10:00:00"))
