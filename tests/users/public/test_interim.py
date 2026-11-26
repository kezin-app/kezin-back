import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.modules.users.public.account_merge_service import InterimAccountMergeService
from app.modules.users.public.account_reader import InterimAccountReader
from app.modules.users.public.consent_status_reader import InterimConsentStatusReader
from app.modules.users.public.person_reader import InterimPersonReader

_UNIMPLEMENTED: list[tuple[str, Callable[[], Awaitable[Any]]]] = [
    (
        "AccountReader.get_languages",
        lambda: InterimAccountReader(AsyncMock()).get_languages([uuid4()]),
    ),
    (
        "AccountReader.get_notification_profiles",
        lambda: InterimAccountReader(AsyncMock()).get_notification_profiles([uuid4()]),
    ),
    (
        "AccountReader.list_active_user_ids",
        lambda: InterimAccountReader(AsyncMock()).list_active_user_ids(0, 10),
    ),
    (
        "AccountReader.list_staff_user_ids",
        lambda: InterimAccountReader(AsyncMock()).list_staff_user_ids(["admin"]),
    ),
    (
        "AccountReader.filter_erased",
        lambda: InterimAccountReader(AsyncMock()).filter_erased([uuid4()]),
    ),
    (
        "ConsentStatusReader.get_marketing_consents",
        lambda: InterimConsentStatusReader().get_marketing_consents([uuid4()]),
    ),
    (
        "ConsentStatusReader.list_marketing_consenting_user_ids",
        lambda: InterimConsentStatusReader().list_marketing_consenting_user_ids(0, 10),
    ),
    (
        "PersonReader.search_by_display_name",
        lambda: InterimPersonReader(AsyncMock()).search_by_display_name("Ali", 0, 10),
    ),
]


@pytest.mark.parametrize(
    ("port_method", "call"), _UNIMPLEMENTED, ids=[name for name, _ in _UNIMPLEMENTED]
)
def test_unimplemented_port_method_names_the_users_epic(
    port_method: str, call: Callable[[], Awaitable[Any]]
) -> None:
    with pytest.raises(NotImplementedError, match="users epic") as raised:
        asyncio.run(call())

    assert port_method in str(raised.value)


def test_interim_adapter_docstrings_start_with_the_interim_marker() -> None:
    for adapter in (
        InterimAccountReader,
        InterimConsentStatusReader,
        InterimAccountMergeService,
        InterimPersonReader,
    ):
        assert adapter.__doc__ is not None
        assert adapter.__doc__.startswith("INTERIM (epic 2):")
