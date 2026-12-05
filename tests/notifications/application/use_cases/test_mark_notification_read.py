import asyncio
from uuid import uuid4

import pytest

from app.modules.notifications.application.use_cases.mark_notification_read import (
    MarkNotificationReadUseCase,
)
from app.modules.notifications.domain.exceptions import NotificationNotFoundError
from tests.notifications.application.use_cases._center_doubles import (
    NOW,
    USER,
    CenterRepository,
    UnitOfWork,
    center_item,
)


def test_an_item_is_marked_read_committed_and_the_new_badge_returned() -> None:
    item = center_item()
    notifications, unit_of_work = CenterRepository([item, center_item()]), UnitOfWork()
    use_case = MarkNotificationReadUseCase(
        notifications,  # type: ignore[arg-type]
        unit_of_work,
        clock=lambda: NOW,
    )

    assert asyncio.run(use_case.execute(USER, item.id)) == 1
    assert asyncio.run(use_case.execute(USER, item.id)) == 1
    assert unit_of_work.commits == 2
    assert ("mark_read", (USER, item.id, NOW)) in notifications.calls


def test_an_id_that_is_not_a_live_item_of_the_caller_is_not_found() -> None:
    unit_of_work = UnitOfWork()
    use_case = MarkNotificationReadUseCase(
        CenterRepository([center_item()]),  # type: ignore[arg-type]
        unit_of_work,
        clock=lambda: NOW,
    )

    with pytest.raises(NotificationNotFoundError):
        asyncio.run(use_case.execute(USER, uuid4()))
    assert unit_of_work.commits == 0
