"""The person reference of API responses (story 2-7)."""

from uuid import uuid4

import pytest

from app.common.contracts.media import MediaImageValue
from app.common.contracts.people import PersonRefValue
from app.common.localization.service import reset_locale, set_locale
from app.common.responses.person_ref import PersonRef

TO_USER = uuid4()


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
