import asyncio

from app.modules.notifications.application.use_cases.mark_all_read import MarkAllReadUseCase
from tests.notifications.application.use_cases._center_doubles import (
    NOW,
    USER,
    CenterRepository,
    UnitOfWork,
    center_item,
)


def test_every_item_is_marked_read_and_the_badge_is_cleared() -> None:
    notifications = CenterRepository([center_item(), center_item(counts_in_badge=False)])
    unit_of_work = UnitOfWork()

    count = asyncio.run(
        MarkAllReadUseCase(
            notifications,  # type: ignore[arg-type]
            unit_of_work,
            clock=lambda: NOW,
        ).execute(USER)
    )

    assert count == 0
    assert all(item.is_read for item in notifications.items)
    assert unit_of_work.commits == 1
    assert ("mark_all_read", (USER, NOW)) in notifications.calls
