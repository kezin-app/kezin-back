from uuid import uuid4

import pytest

from app.modules.media.application.mappers.moderation_event_mapper import (
    parse_finalize,
    parse_hide,
    parse_purged_media_ids,
    parse_restore,
)

AT = "2026-11-29T08:00:00+00:00"


def _applied(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "action_id": str(uuid4()),
        "action_type": "hide_profile_photo",
        "target_type": "avatar",
        "target_id": str(uuid4()),
        "appeal_until": "2026-12-09T08:00:00+00:00",
        "occurred_at": AT,
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize("target", ["avatar", "cover_photo", "photo"])
@pytest.mark.parametrize("action", ["hide_profile_photo", "hide_content", "remove_content"])
def test_a_hide_of_an_image_is_read(target: str, action: str) -> None:
    payload = _applied(target_type=target, action_type=action)

    command = parse_hide(payload)

    assert command is not None and str(command.media_id) == payload["target_id"]
    assert command.appeal_until is not None and command.occurred_at.tzinfo is not None


def test_a_hide_without_an_appeal_window_has_none() -> None:
    command = parse_hide(_applied(appeal_until=None))
    assert command is not None and command.appeal_until is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"target_type": "event"},
        {"target_type": "user"},
        {"action_type": "warn"},
        {"action_type": "ban", "target_type": "user"},
    ],
)
def test_another_target_or_action_is_ignored_without_reading_the_rest(
    overrides: dict[str, object],
) -> None:
    assert parse_hide({"target_type": "x", "action_type": "y", **overrides}) is None


def test_a_malformed_actionable_payload_raises() -> None:
    with pytest.raises((KeyError, ValueError)):
        parse_hide(_applied(target_id=7))
    with pytest.raises(KeyError):
        parse_hide({"target_type": "avatar", "action_type": "hide_content"})
    with pytest.raises(ValueError):
        parse_hide(_applied(occurred_at="2026-11-29T08:00:00"))


def test_restore_and_finalize_are_read() -> None:
    target, action = str(uuid4()), str(uuid4())

    restore = parse_restore(
        {
            "target_type": "photo",
            "reverted_action_type": "hide_content",
            "target_id": target,
            "reverted_action_id": action,
            "occurred_at": AT,
        }
    )
    finalize = parse_finalize(
        {
            "target_type": "cover_photo",
            "action_type": "remove_content",
            "target_id": target,
            "action_id": action,
        }
    )

    assert restore is not None and str(restore.reverted_action_id) == action
    assert finalize is not None and str(finalize.action_id) == action
    assert parse_restore({"target_type": "event", "reverted_action_type": "warn"}) is None
    assert parse_finalize({"target_type": "photo", "action_type": "ban"}) is None


def test_purged_media_ids_are_read() -> None:
    ids = [uuid4(), uuid4()]

    assert parse_purged_media_ids({"media_ids": [str(i) for i in ids]}) == tuple(ids)
    assert parse_purged_media_ids({"media_ids": []}) == ()
    with pytest.raises(ValueError):
        parse_purged_media_ids({"media_ids": "nope"})
