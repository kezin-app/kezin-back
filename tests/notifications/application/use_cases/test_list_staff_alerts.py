import asyncio
import logging

import pytest

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.modules.notifications.application.use_cases.list_staff_alerts import (
    ListStaffAlertsUseCase,
)
from app.modules.notifications.domain.enums import StaffAlertType
from app.modules.notifications.domain.rules.staff_alerts import LISTED_ALERT_TYPES
from tests.notifications.application.use_cases._staff_inbox_doubles import (
    NOW,
    Inbox,
    inbox_item,
    staff,
)


def _request(**values: object) -> BaseListRequest:
    defaults: dict[str, object] = {
        "page_number": 1,
        "limit": 20,
        "sorting_method": SortingMethod.DESC,
        "sort_key": "created_at",
    }
    return BaseListRequest.model_validate({**defaults, **values})


def _list(inbox: Inbox, request: BaseListRequest | None = None, **filters: object):  # type: ignore[no-untyped-def]
    use_case = ListStaffAlertsUseCase(inbox)  # type: ignore[arg-type]
    return asyncio.run(
        use_case.execute(
            staff(),
            request or _request(),
            unread_only=bool(filters.get("unread_only", False)),
            alert_type=filters.get("alert_type"),  # type: ignore[arg-type]
            language=str(filters.get("language", "en")),
        )
    )


def test_newest_first_with_rendered_texts_and_the_badge() -> None:
    old = inbox_item(minutes=0)
    new = inbox_item(
        StaffAlertType.CASE_OVERDUE, minutes=5, params={"case_number": "R-000123"}, read_at=NOW
    )
    inbox = Inbox([old, new])

    page = _list(inbox)

    assert [dto.item.id for dto in page.items] == [new.id, old.id]
    assert page.items[0].text.title == "Case overdue"
    assert "R-000123" in page.items[0].text.message
    assert page.unread_count == 1
    assert page.pagination.total_items == 2
    assert ("list", ("moderator", LISTED_ALERT_TYPES, False, True)) in inbox.calls


def test_ascending_order_and_pages() -> None:
    items = [inbox_item(minutes=minute) for minute in range(3)]

    page = _list(Inbox(items), _request(sorting_method=SortingMethod.ASC, limit=2, page_number=2))

    assert [dto.item.id for dto in page.items] == [items[2].id]
    assert page.pagination.total_items == 3


def test_filters_narrow_the_page_but_not_the_badge() -> None:
    unread = inbox_item(StaffAlertType.EMERGENCY_ADMIN_ACTIVITY)
    read = inbox_item(StaffAlertType.EMERGENCY_ADMIN_ACTIVITY, read_at=NOW)
    other = inbox_item(StaffAlertType.AGE_REVIEW_QUEUED)
    inbox = Inbox([unread, read, other])

    page = _list(inbox, unread_only=True, alert_type=StaffAlertType.EMERGENCY_ADMIN_ACTIVITY)

    assert [dto.item.id for dto in page.items] == [unread.id]
    assert page.unread_count == 2
    assert ("count_unread", ("moderator", LISTED_ALERT_TYPES)) in inbox.calls


def test_texts_follow_the_language() -> None:
    page = _list(Inbox([inbox_item()]), language="ru")

    assert page.items[0].text.title == "Запрос на подтверждение возраста"


def test_an_unknown_sort_key_is_refused() -> None:
    with pytest.raises(InvalidSortKeyError):
        _list(Inbox([]), _request(sort_key="alert_type"))


def test_an_alert_that_cannot_be_rendered_is_left_out_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken = inbox_item(StaffAlertType.CASE_OVERDUE, params={})
    fine = inbox_item(minutes=1)

    with caplog.at_level(logging.ERROR):
        page = _list(Inbox([broken, fine]))

    assert [dto.item.id for dto in page.items] == [fine.id]
    assert page.pagination.total_items == 2
    assert any(record.message == "staff_alert_render_failed" for record in caplog.records)
