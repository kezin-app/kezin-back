import pytest

from app.modules.reports.domain.enums import Category, TargetType
from app.modules.reports.domain.rules.categories_listing import selectable_categories


@pytest.mark.parametrize("target_type", list(TargetType))
def test_r10_is_never_selectable_and_the_order_is_r1_to_r17(target_type: TargetType) -> None:
    categories = selectable_categories(target_type)

    assert Category.R10 not in categories
    assert list(categories) == sorted(categories, key=lambda category: int(category.value[1:]))


def test_the_avatar_list_is_the_one_of_brq_11_a12() -> None:
    assert [c.value for c in selectable_categories(TargetType.AVATAR)] == [
        "r3",
        "r5",
        "r7",
        "r12",
        "r13",
        "r16",
    ]


def test_platform_offers_the_platform_action_and_other() -> None:
    assert [c.value for c in selectable_categories(TargetType.PLATFORM)] == ["r15", "r16"]
