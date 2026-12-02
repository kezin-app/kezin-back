from uuid import uuid4

import pytest

from app.modules.media.application.mappers.user_event_mapper import (
    parse_legal_hold_released,
    parse_user_deleted,
)


def _deleted(*scopes: dict[str, object]) -> dict[str, object]:
    return {
        "user_id": str(uuid4()),
        "deleted_at": "2026-11-29T08:00:00+00:00",
        "held_scopes": list(scopes),
    }


def test_only_media_scopes_hold_images() -> None:
    held, other = uuid4(), uuid4()

    command = parse_user_deleted(
        _deleted(
            {
                "hold_id": str(uuid4()),
                "module": "media",
                "object_type": "media",
                "object_ids": [str(held)],
            },
            {
                "hold_id": str(uuid4()),
                "module": "chats",
                "object_type": "message",
                "object_ids": [str(other)],
            },
        )
    )

    assert command.held_ids == {held} and command.held_all is False


def test_a_media_scope_without_ids_holds_every_image() -> None:
    command = parse_user_deleted(
        _deleted(
            {"hold_id": str(uuid4()), "module": "media", "object_type": "media", "object_ids": []}
        )
    )
    assert command.held_all is True and command.held_ids == frozenset()


def test_no_scope_holds_nothing_and_a_bad_payload_raises() -> None:
    command = parse_user_deleted(_deleted())
    assert (command.held_all, command.held_ids) == (False, frozenset())
    with pytest.raises(ValueError):
        parse_user_deleted({"user_id": str(uuid4()), "held_scopes": "nope"})
    with pytest.raises(KeyError):
        parse_user_deleted({"user_id": str(uuid4())})


def test_a_released_hold_of_media_is_read_and_another_module_is_ignored() -> None:
    user, first = uuid4(), uuid4()
    base = {"hold_id": str(uuid4()), "user_id": str(user), "object_type": "media"}

    listed = parse_legal_hold_released({**base, "module": "media", "object_ids": [str(first)]})
    everything = parse_legal_hold_released({**base, "module": "media", "object_ids": []})

    assert listed is not None and listed.media_ids == {first} and not listed.all_media
    assert everything is not None and everything.all_media
    assert parse_legal_hold_released({**base, "module": "chats", "object_ids": []}) is None
