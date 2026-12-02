"""Which categories a client may pick and how the list is sorted (reports.yaml
`reports_list_categories`; BRQ-11 A5, S5)."""

from app.modules.reports.domain.enums import Category, TargetType
from app.modules.reports.domain.rules.categories import (
    CATEGORIES_BY_TARGET_TYPE,
    SYSTEM_ONLY_CATEGORIES,
)

CATEGORY_SORT_KEYS: tuple[str, ...] = ("position",)
EMERGENCY_HINT_CATEGORY = Category.R1
IMAGE_RIGHTS_CATEGORY = Category.R13


def selectable_categories(target_type: TargetType) -> tuple[Category, ...]:
    """Categories of the target type in display order r1..r17, without the system-only r10."""
    allowed = CATEGORIES_BY_TARGET_TYPE[target_type] - SYSTEM_ONLY_CATEGORIES
    return tuple(category for category in Category if category in allowed)
