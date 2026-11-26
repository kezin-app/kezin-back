import asyncio
from uuid import uuid4

import pytest

from app.modules.users.public.consent_status_reader import InterimConsentStatusReader


def test_pending_consents_are_always_false_before_the_users_epic() -> None:
    assert asyncio.run(InterimConsentStatusReader().has_pending_consents(uuid4())) is False


def test_interim_adapter_docstring_starts_with_the_interim_marker() -> None:
    assert (InterimConsentStatusReader.__doc__ or "").startswith("INTERIM (epic 2):")


@pytest.mark.parametrize("method", ["get_marketing_consents", "list_marketing_consenting_user_ids"])
def test_unimplemented_methods_name_users_story_6(method: str) -> None:
    reader = InterimConsentStatusReader()
    call = (
        reader.get_marketing_consents([uuid4()])
        if method == "get_marketing_consents"
        else reader.list_marketing_consenting_user_ids(0, 10)
    )

    with pytest.raises(NotImplementedError, match="users story 6") as raised:
        asyncio.run(call)

    assert f"ConsentStatusReader.{method}" in str(raised.value)
