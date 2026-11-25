import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.common.contracts.account_merge import AccountMergeNotAllowed
from app.modules.users.application.mappers.account_summary_mapper import (
    ROLE_FROM_TEMPLATE,
    STATUS_FROM_TEMPLATE,
    account_summary_from_template,
)
from app.modules.users.application.mappers.person_ref_mapper import person_ref_from_template
from app.modules.users.domain.enums import UserRole, UserStatus
from app.modules.users.public.account_merge_service import InterimAccountMergeService
from app.modules.users.public.account_reader import InterimAccountReader
from app.modules.users.public.consent_status_reader import InterimConsentStatusReader
from app.modules.users.public.person_reader import InterimPersonReader


@pytest.mark.parametrize(
    ("template_status", "status"),
    [
        ("active", "active"),
        ("blocked", "banned"),
        ("deletion_requested", "deletion_requested"),
        ("deleted", "deleted"),
    ],
)
def test_account_summary_maps_the_template_status(template_status: str, status: str) -> None:
    user_id = uuid4()

    summary = account_summary_from_template(user_id, "user", template_status, 7)

    assert summary.user_id == user_id
    assert summary.status == status
    assert summary.authorization_version == 7


@pytest.mark.parametrize("role", ["user", "admin", "super_admin"])
def test_account_summary_keeps_the_template_role(role: str) -> None:
    assert account_summary_from_template(uuid4(), role, "active", 1).role == role


def test_account_summary_has_no_hold_details_before_the_users_epic() -> None:
    summary = account_summary_from_template(uuid4(), "user", "blocked", 1)

    assert summary.status_until is None
    assert summary.status_reason_code is None
    assert summary.status_case_id is None
    assert summary.deletion_due_on is None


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


def test_pending_consents_are_always_false_before_the_users_epic() -> None:
    assert asyncio.run(InterimConsentStatusReader().has_pending_consents(uuid4())) is False


def test_person_refs_of_no_ids_read_nothing() -> None:
    session = AsyncMock()

    assert asyncio.run(InterimPersonReader(session).get_person_refs([])) == {}
    session.execute.assert_not_called()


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


def test_template_maps_cover_every_template_role_and_status() -> None:
    assert set(ROLE_FROM_TEMPLATE) == {role.value for role in UserRole}
    assert set(STATUS_FROM_TEMPLATE) == {status.value for status in UserStatus}


def test_account_summaries_of_no_ids_read_nothing() -> None:
    session = AsyncMock()

    assert asyncio.run(InterimAccountReader(session).get_account_summaries([])) == {}
    session.execute.assert_not_called()


def test_merge_into_the_same_account_is_refused_without_reading() -> None:
    repository_for = Mock()
    user_id = uuid4()

    with pytest.raises(AccountMergeNotAllowed):
        asyncio.run(
            InterimAccountMergeService(repository_for).close_provisional_account(
                AsyncMock(), user_id, user_id
            )
        )
    repository_for.assert_not_called()


def test_interim_adapter_docstrings_start_with_the_interim_marker() -> None:
    for adapter in (
        InterimAccountReader,
        InterimConsentStatusReader,
        InterimAccountMergeService,
        InterimPersonReader,
    ):
        assert adapter.__doc__ is not None
        assert adapter.__doc__.startswith("INTERIM (epic 2):")
