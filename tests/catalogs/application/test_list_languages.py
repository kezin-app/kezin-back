import asyncio

import pytest

from app.common.localization.service import reset_locale, set_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.modules.catalogs.application.use_cases.list_languages import ListLanguagesUseCase


def _run(locale: str = "en", **values: object):
    token = set_locale(locale)
    try:
        request = BaseListRequest.model_validate(
            {"sort_key": "position", "sorting_method": "asc", **values}
        )
        return asyncio.run(ListLanguagesUseCase().execute(request))
    finally:
        reset_locale(token)


def test_languages_come_in_the_decided_order_with_localized_names() -> None:
    page = _run("kk")

    assert [(item.code, item.name) for item in page.items] == [
        ("kk", "Қазақ тілі"),
        ("ru", "Орыс тілі"),
        ("en", "Ағылшын тілі"),
        ("other", "Басқа"),
    ]
    assert (page.pagination.total_items, page.pagination.total_pages) == (4, 1)


def test_an_unsupported_locale_falls_back_to_russian() -> None:
    assert [item.name for item in _run("de").items][:2] == ["Казахский", "Русский"]


def test_descending_reverses_the_order() -> None:
    assert [item.code for item in _run(sorting_method=SortingMethod.DESC).items] == [
        "other",
        "en",
        "ru",
        "kk",
    ]


def test_pagination_slices_the_four_languages() -> None:
    page = _run(limit=3, page_number=2)

    assert [item.code for item in page.items] == ["other"]
    assert (
        page.pagination.total_pages,
        page.pagination.has_next,
        page.pagination.has_previous,
    ) == (
        2,
        False,
        True,
    )


def test_a_page_past_the_end_is_empty() -> None:
    assert _run(page_number=5).items == ()


@pytest.mark.parametrize("sort_key", ["name", "created_at"])
def test_any_other_sort_key_is_invalid(sort_key: str) -> None:
    with pytest.raises(InvalidSortKeyError) as raised:
        _run(sort_key=sort_key)
    assert raised.value.allowed_sort_keys == ["position"]
