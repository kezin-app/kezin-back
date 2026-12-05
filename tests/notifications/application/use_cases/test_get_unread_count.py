import asyncio

from app.modules.notifications.application.use_cases.get_unread_count import (
    GetUnreadCountUseCase,
)
from tests.notifications.application.use_cases._center_doubles import (
    NOW,
    USER,
    CenterRepository,
    center_item,
)


def test_the_badge_counts_unread_items_that_count_in_it() -> None:
    notifications = CenterRepository(
        [center_item(), center_item(is_read=True), center_item(counts_in_badge=False)]
    )

    count = asyncio.run(
        GetUnreadCountUseCase(notifications, clock=lambda: NOW).execute(USER)  # type: ignore[arg-type]
    )

    assert count == 1
    assert notifications.calls == [("count_unread", (USER, NOW))]
