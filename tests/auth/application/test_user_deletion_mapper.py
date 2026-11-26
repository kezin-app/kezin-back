from typing import Any
from uuid import uuid4

import pytest

from app.modules.auth.application.mappers.user_deletion_mapper import parse_user_deletion


def test_only_ids_held_for_module_auth_are_kept() -> None:
    user_id, held_a, held_b, other = uuid4(), uuid4(), uuid4(), uuid4()

    deletion = parse_user_deletion(
        {
            "user_id": str(user_id),
            "deleted_at": "2026-11-25T22:00:00+00:00",
            "held_scopes": [
                {
                    "hold_id": str(uuid4()),
                    "module": "auth",
                    "object_type": "identity",
                    "object_ids": [str(held_a)],
                },
                {
                    "hold_id": str(uuid4()),
                    "module": "auth",
                    "object_type": "session",
                    "object_ids": [str(held_b)],
                },
                {
                    "hold_id": str(uuid4()),
                    "module": "media",
                    "object_type": "media",
                    "object_ids": [str(other)],
                },
            ],
        },
        aggregate_id=user_id,
    )

    assert deletion.user_id == user_id
    assert deletion.kept_object_ids == frozenset({held_a, held_b})


def test_no_held_scopes_keeps_nothing() -> None:
    user_id = uuid4()

    deletion = parse_user_deletion(
        {"user_id": str(user_id), "held_scopes": []}, aggregate_id=user_id
    )

    assert deletion.user_id == user_id
    assert deletion.kept_object_ids == frozenset()


USER_ID = uuid4()


@pytest.mark.parametrize(
    "payload",
    [
        {"held_scopes": []},
        {"user_id": "not-a-uuid", "held_scopes": []},
        {"user_id": str(USER_ID)},
        {"user_id": str(USER_ID), "held_scopes": ["auth"]},
        {"user_id": str(USER_ID), "held_scopes": [{"module": "auth", "object_ids": "x"}]},
        {"user_id": str(USER_ID), "held_scopes": [{"module": "auth", "object_ids": [1]}]},
        {"user_id": str(USER_ID), "held_scopes": [{"object_ids": [str(uuid4())]}]},
        {"user_id": str(USER_ID), "held_scopes": [{"module": None, "object_ids": []}]},
    ],
)
def test_a_malformed_payload_raises(payload: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        parse_user_deletion(payload, aggregate_id=USER_ID)


def test_a_user_id_that_is_not_the_aggregate_id_raises() -> None:
    with pytest.raises(ValueError, match="aggregate_id"):
        parse_user_deletion({"user_id": str(uuid4()), "held_scopes": []}, aggregate_id=uuid4())
