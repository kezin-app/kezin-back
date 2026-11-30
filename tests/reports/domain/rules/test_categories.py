import pytest

from app.modules.reports.domain.enums import Category, TargetType
from app.modules.reports.domain.rules.categories import (
    CATEGORIES_BY_TARGET_TYPE,
    categories_for,
    is_category_allowed,
)


def test_every_target_type_has_a_category_list() -> None:
    assert set(CATEGORIES_BY_TARGET_TYPE) == set(TargetType)


@pytest.mark.parametrize(
    ("target_type", "expected"),
    [
        ("avatar", {"r3", "r5", "r7", "r12", "r13", "r16"}),
        ("cover_photo", {"r3", "r5", "r7", "r12", "r13", "r16"}),
        ("photo", {"r3", "r5", "r7", "r13", "r16"}),
        ("platform", {"r15", "r16"}),
        ("invitation", {"r11"}),
        ("message", {"r1", "r3", "r4", "r5", "r6", "r7", "r8", "r11", "r16"}),
    ],
)
def test_category_lists_follow_the_contract(target_type: str, expected: set[str]) -> None:
    assert {c.value for c in categories_for(TargetType(target_type))} == expected


def test_event_and_user_lists_follow_the_contract() -> None:
    event = {c.value for c in categories_for(TargetType.EVENT)}
    user = {c.value for c in categories_for(TargetType.USER)}

    assert event == {f"r{n}" for n in (1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 14, 16, 17)}
    assert user == {f"r{n}" for n in (1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 16)}


def test_r10_is_offered_for_no_target_type() -> None:
    assert not any(Category.R10 in value for value in CATEGORIES_BY_TARGET_TYPE.values())


def test_a_guest_may_complain_about_an_event_or_the_platform_only() -> None:
    assert is_category_allowed(TargetType.EVENT, Category.R9, guest=True)
    assert is_category_allowed(TargetType.PLATFORM, Category.R15, guest=True)
    assert not is_category_allowed(TargetType.USER, Category.R1, guest=True)
    assert is_category_allowed(TargetType.USER, Category.R1)
