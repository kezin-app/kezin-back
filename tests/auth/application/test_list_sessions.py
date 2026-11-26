"""The sessions list (story 2-3) on in-memory doubles."""

from dataclasses import replace

import pytest

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from tests.auth.session_world import NOW, World


def test_list_has_only_the_active_sessions_of_the_caller_and_marks_the_current_one() -> None:
    world = World(sessions_of_user=4)
    revoked, expired, staff = world.sessions[1], world.sessions[2], world.sessions[3]
    world.repository.sessions[revoked.id] = replace(revoked, revoked_at=NOW)
    world.repository.sessions[expired.id] = replace(expired, expires_at=NOW)
    world.repository.sessions[staff.id] = replace(staff, kind="staff")

    page = world.list()

    (item,) = page.items
    assert item.session_id == world.current.id
    assert item.is_current is True
    assert item.platform == "ios"
    assert item.device_label == "iPhone"
    assert item.app_version == "1.0.0"
    assert page.pagination.total_items == 1


@pytest.mark.parametrize(
    ("sort_key", "sorting_method", "expected_order"),
    [
        ("created_at", "desc", [0, 1, 2]),
        ("created_at", "asc", [2, 1, 0]),
        ("last_active_at", "desc", [2, 1, 0]),
        ("last_active_at", "asc", [0, 1, 2]),
    ],
)
def test_list_sorts_by_the_allowed_keys(
    sort_key: str, sorting_method: str, expected_order: list[int]
) -> None:
    world = World(sessions_of_user=3)

    page = world.list(sort_key=sort_key, sorting_method=sorting_method)

    assert [item.session_id for item in page.items] == [
        world.sessions[index].id for index in expected_order
    ]
    assert [item.is_current for item in page.items] == [index == 0 for index in expected_order]


def test_list_pages_with_the_platform_pagination() -> None:
    world = World(sessions_of_user=3)

    page = world.list(page_number=2, limit=2, sorting_method=SortingMethod.DESC)

    assert [item.session_id for item in page.items] == [world.sessions[2].id]
    assert page.pagination.total_items == 3
    assert page.pagination.total_pages == 2
    assert page.pagination.has_previous is True
    assert page.pagination.has_next is False


def test_list_refuses_another_sort_key() -> None:
    world = World()

    with pytest.raises(InvalidSortKeyError):
        world.list(sort_key="platform")
