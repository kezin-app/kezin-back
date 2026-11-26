from uuid import uuid4

import pytest

from app.modules.users.application.mappers.person_ref_mapper import person_ref_from_template


@pytest.mark.parametrize(
    ("template_status", "is_deleted"),
    [
        ("active", False),
        ("blocked", False),
        ("deletion_requested", True),
        ("deleted", True),
    ],
)
def test_person_ref_is_deleted_follows_the_template_status(
    template_status: str, is_deleted: bool
) -> None:
    assert person_ref_from_template(uuid4(), template_status, "Aliya").is_deleted is is_deleted


def test_person_ref_uses_the_profile_name_without_avatar_or_commercial_flag() -> None:
    user_id = uuid4()

    person = person_ref_from_template(user_id, "active", "Aliya")

    assert person.user_id == user_id
    assert person.display_name == "Aliya"
    assert person.avatar is None
    assert person.is_commercial is False


def test_person_ref_without_a_profile_has_an_empty_name() -> None:
    assert person_ref_from_template(uuid4(), "active", None).display_name == ""
