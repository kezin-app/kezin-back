"""Stored account-link entries, the identity reader's masked phone and the person reference
of the link preview (story 2-7)."""

import json
from typing import Any
from uuid import uuid4

import pytest

from app.common.contracts.media import MediaImageValue
from app.common.contracts.people import PersonRefValue
from app.common.localization.service import reset_locale, set_locale
from app.common.responses.person_ref import PersonRef
from app.modules.auth.domain.rules.otp import phone_last4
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


def test_the_masked_phone_is_its_last_four_digits() -> None:
    assert phone_last4(PHONE) == "0042"


@pytest.mark.parametrize(
    ("locale", "name"), [("en", "Deleted user"), ("ru", "Удалённый пользователь")]
)
def test_a_deleted_person_shows_the_localized_name_and_no_avatar(locale: str, name: str) -> None:
    value = PersonRefValue(
        user_id=TO_USER,
        display_name="Aigerim",
        avatar=None,
        is_deleted=True,
        is_commercial=False,
    )
    token = set_locale(locale)
    try:
        ref = PersonRef.from_value(value)
    finally:
        reset_locale(token)

    assert ref.model_dump() == {
        "user_id": TO_USER,
        "display_name": name,
        "avatar": None,
        "is_deleted": True,
    }


def test_a_person_is_passed_through_with_the_avatar_mapped() -> None:
    media_id = uuid4()
    value = PersonRefValue(
        user_id=TO_USER,
        display_name="Aigerim",
        avatar=MediaImageValue(
            media_id=media_id,
            url="https://media.example/avatar.webp",
            alt_text=None,
            width=256,
            height=256,
        ),
        is_deleted=False,
        is_commercial=True,
    )

    assert PersonRef.from_value(value).model_dump() == {
        "user_id": TO_USER,
        "display_name": "Aigerim",
        "avatar": {
            "media_id": media_id,
            "url": "https://media.example/avatar.webp",
            "alt_text": None,
            "width": 256,
            "height": 256,
        },
        "is_deleted": False,
    }
