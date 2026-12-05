import asyncio
from datetime import timedelta
from typing import Any, cast

import pytest

from app.common.contracts.event_facts import EventReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.modules.notifications.application.dto import CenterPageDto
from app.modules.notifications.application.use_cases.list_notifications import (
    ListNotificationsUseCase,
)
from app.modules.notifications.domain.entities import CenterItem
from app.modules.notifications.domain.enums import NotificationType as T
from app.modules.notifications.domain.enums import NotificationVariant as V
from tests.notifications.application.use_cases._center_doubles import (
    NOW,
    USER,
    CenterRepository,
    EventSummaries,
    center_item,
)

START_AT = "2026-12-05T13:00:00+00:00"


def _list(
    items: list[CenterItem],
    *,
    events: EventSummaries | None = None,
    language: str = "en",
    **request: Any,
) -> CenterPageDto:
    use_case = ListNotificationsUseCase(
        CenterRepository(items),  # type: ignore[arg-type]
        cast(EventReader, events or EventSummaries()),
        clock=lambda: NOW,
    )
    return asyncio.run(use_case.execute(USER, BaseListRequest(**request), language))


def _reminder(**params: str) -> CenterItem:
    return center_item(
        type=T.REMINDER_2H,
        variant=None,
        params={"event_title": "Board games", "start_at": START_AT, **params},
    )


def test_items_are_rendered_for_the_language_newest_first_with_the_page() -> None:
    older = center_item(created_at=NOW - timedelta(days=2), is_read=True)
    newer = center_item(variant=V.DECLINED)

    page = _list([older, newer], language="ru", limit=1)

    assert [dto.item.id for dto in page.items] == [newer.id]
    assert page.items[0].text.title
    assert "Board games" in page.items[0].text.message
    assert page.pagination.total_items == 2
    assert page.pagination.has_next is True


def test_ascending_order_reverses_the_page() -> None:
    older = center_item(created_at=NOW - timedelta(days=2))
    newer = center_item()

    page = _list([newer, older], sorting_method=SortingMethod.ASC)

    assert [dto.item.id for dto in page.items] == [older.id, newer.id]


def test_any_other_sort_key_is_refused() -> None:
    with pytest.raises(InvalidSortKeyError):
        _list([], sort_key="type")


def test_a_private_reminder_shows_the_address_to_a_member() -> None:
    item = _reminder()
    assert item.event_id is not None
    events = EventSummaries({item.event_id: "Abay Ave 10"})

    page = _list([item], events=events, language="kk")

    assert "Abay Ave 10" in page.items[0].text.message
    assert events.calls == [([item.event_id], USER, "kk")]


def test_a_private_reminder_says_see_the_event_to_anyone_else() -> None:
    item = _reminder()
    assert item.event_id is not None

    page = _list([item], events=EventSummaries({item.event_id: None}))

    assert page.items[0].text.message.endswith("See the event for details")


def test_a_reminder_with_a_stored_place_and_other_types_read_no_event() -> None:
    events = EventSummaries()

    page = _list([_reminder(meeting_point="Main gate"), center_item()], events=events)

    assert any("Main gate" in dto.text.message for dto in page.items)
    assert events.calls == []


def test_an_item_the_catalog_cannot_render_is_left_out() -> None:
    broken = center_item(type=T.CASE_UPDATE, variant=V.APPROVED)
    fine = center_item(created_at=NOW - timedelta(days=1))

    page = _list([broken, fine])

    assert [dto.item.id for dto in page.items] == [fine.id]
