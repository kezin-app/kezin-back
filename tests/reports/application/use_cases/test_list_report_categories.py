import asyncio

import pytest

from app.common.localization.service import reset_locale, set_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.modules.reports.application.use_cases.list_report_categories import (
    ListReportCategoriesUseCase,
)
from app.modules.reports.domain.enums import TargetType


def _request(**values: object) -> BaseListRequest:
    return BaseListRequest.model_validate(
        {"sorting_method": SortingMethod.ASC, "sort_key": "position", **values}
    )


def _run(target_type: TargetType, request: BaseListRequest, locale: str = "en"):
    token = set_locale(locale)
    try:
        return asyncio.run(ListReportCategoriesUseCase().execute(target_type, request))
    finally:
        reset_locale(token)


def test_the_flags_mark_r1_and_r13_only() -> None:
    page = _run(TargetType.PHOTO, _request())
    assert [(i.code.value, i.allows_image_rights_claim) for i in page.items] == [
        ("r3", False),
        ("r5", False),
        ("r7", False),
        ("r13", True),
        ("r16", False),
    ]
    event = _run(TargetType.EVENT, _request())
    assert [i.code.value for i in event.items if i.shows_emergency_hint] == ["r1"]


def test_labels_follow_the_request_language() -> None:
    ru = _run(TargetType.PLATFORM, _request(), "ru")
    assert [i.label for i in ru.items] == ["Действия платформы", "Другое"]
    assert _run(TargetType.PLATFORM, _request(), "en").items[1].label == "Other"


def test_descending_order_and_paging() -> None:
    page = _run(TargetType.EVENT, _request(sorting_method=SortingMethod.DESC, limit=2))
    assert [i.code.value for i in page.items] == ["r17", "r16"]
    assert page.pagination.total_items == 13 and page.pagination.has_next


def test_an_unknown_sort_key_is_refused() -> None:
    with pytest.raises(InvalidSortKeyError):
        _run(TargetType.EVENT, _request(sort_key="name"))
