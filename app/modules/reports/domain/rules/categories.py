"""Categories offered per target type (reports.md §2.10; Decision Q-REPORTS-2, D-21)."""

from collections.abc import Mapping

from app.modules.reports.domain.enums import Category, TargetType

C = Category

CATEGORIES_BY_TARGET_TYPE: Mapping[TargetType, frozenset[Category]] = {
    TargetType.EVENT: frozenset(
        {C.R1, C.R2, C.R3, C.R4, C.R5, C.R6, C.R7, C.R8, C.R9, C.R11, C.R14, C.R16, C.R17}
    ),
    TargetType.USER: frozenset(
        {C.R1, C.R2, C.R3, C.R4, C.R5, C.R6, C.R7, C.R8, C.R11, C.R12, C.R16}
    ),
    TargetType.AVATAR: frozenset({C.R3, C.R5, C.R7, C.R12, C.R13, C.R16}),
    TargetType.COVER_PHOTO: frozenset({C.R3, C.R5, C.R7, C.R12, C.R13, C.R16}),
    TargetType.PHOTO: frozenset({C.R3, C.R5, C.R7, C.R13, C.R16}),
    TargetType.MESSAGE: frozenset({C.R1, C.R3, C.R4, C.R5, C.R6, C.R7, C.R8, C.R11, C.R16}),
    TargetType.PLATFORM: frozenset({C.R15, C.R16}),
    # An invitation is reported only through the one-tap operation, always as r11.
    TargetType.INVITATION: frozenset({C.R11}),
}

# Guests may complain about an event or the platform only; the categories are the same.
GUEST_TARGET_TYPES: frozenset[TargetType] = frozenset({TargetType.EVENT, TargetType.PLATFORM})

# r10 is created by the system only.
SYSTEM_ONLY_CATEGORIES: frozenset[Category] = frozenset({Category.R10})


def categories_for(target_type: TargetType, *, guest: bool = False) -> frozenset[Category]:
    if guest and target_type not in GUEST_TARGET_TYPES:
        return frozenset()
    return CATEGORIES_BY_TARGET_TYPE[target_type]


def is_category_allowed(
    target_type: TargetType, category: Category, *, guest: bool = False
) -> bool:
    return category in categories_for(target_type, guest=guest)
