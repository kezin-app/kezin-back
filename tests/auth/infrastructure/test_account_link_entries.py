"""Stored account-link entries (story 2-7)."""

import json
from typing import Any
from uuid import uuid4

import pytest

from app.modules.auth.infrastructure.redis._account_link_entries import decode_link, encode_link

PHONE = "+77010000042"
FROM_USER = uuid4()
TO_USER = uuid4()


def _entry(**changes: Any) -> str:
    entry: dict[str, Any] = {
        "from_user_id": str(FROM_USER),
        "to_user_id": str(TO_USER),
        "phone": PHONE,
        "issued_at": "2026-11-25T09:00:00+00:00",
    }
    entry.update(changes)
    return json.dumps(entry)


def test_a_well_formed_entry_round_trips() -> None:
    link = decode_link(_entry())

    assert (link.from_user_id, link.to_user_id, link.phone) == (FROM_USER, TO_USER, PHONE)
    assert decode_link(encode_link(link)) == link


@pytest.mark.parametrize(
    "changes",
    [
        {"from_user_id": None},
        {"to_user_id": "not-a-uuid"},
        {"to_user_id": str(FROM_USER)},
        {"phone": "87010000042"},
        {"phone": None},
        {"issued_at": "2026-11-25T09:00:00"},
        {"issued_at": "2026-11-25T14:00:00+05:00"},
    ],
)
def test_an_entry_that_does_not_describe_one_link_raises(changes: dict[str, Any]) -> None:
    with pytest.raises((ValueError, TypeError)):
        decode_link(_entry(**changes))


def test_a_missing_field_raises() -> None:
    entry = json.loads(_entry())
    del entry["phone"]

    with pytest.raises(KeyError):
        decode_link(json.dumps(entry))
