import json

import pytest

from app.common.contracts.identity import PhoneStatus
from app.modules.users.application.mappers.data_export_document_mapper import (
    data_export_document,
    users_export_section,
)
from tests.users.fakes import make_exported_account


def _section() -> dict:
    return users_export_section(
        make_exported_account(),
        consents=(),
        acknowledgments=(),
        phone_status=PhoneStatus(phone_verified=False, phone_e164=None),
        sign_in_methods=("apple",),
    )


def test_the_users_section_has_exactly_the_six_parts() -> None:
    section = _section()

    assert set(section) == {
        "profile",
        "settings",
        "consents",
        "acknowledgments",
        "phone_status",
        "sign_in_methods",
    }
    assert section["phone_status"] == {"phone_verified": False, "phone_e164": None}
    assert section["sign_in_methods"] == ["apple"]
    assert (section["consents"], section["acknowledgments"]) == ([], [])


def test_the_document_is_utf8_json_with_sorted_keys() -> None:
    body = data_export_document(
        {"settings": {}, "profile": {"display_name": "Айгерім"}}, {"events": {"b": 1, "a": 2}}
    )

    assert (
        body
        == (
            '{"events": {"a": 2, "b": 1}, '
            '"users": {"profile": {"display_name": "Айгерім"}, "settings": {}}}'
        ).encode()
    )
    assert json.loads(body)["users"]["profile"]["display_name"] == "Айгерім"


def test_a_provider_may_not_write_the_users_section() -> None:
    with pytest.raises(ValueError):
        data_export_document(_section(), {"users": {}})
