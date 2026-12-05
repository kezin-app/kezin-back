import asyncio
from datetime import UTC, datetime
from typing import cast

from app.modules.notifications.application.use_cases.purge_expired_notifications import (
    PurgeExpiredNotificationsUseCase,
)
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository

NOW = datetime(2026, 12, 5, 22, 0, tzinfo=UTC)


class _Notifications:
    def __init__(self) -> None:
        self.cutoffs: list[datetime] = []

    async def delete_expired(self, now: datetime) -> int:
        self.cutoffs.append(now)
        return 3


def test_purge_deletes_what_expired_before_now() -> None:
    notifications = _Notifications()

    deleted = asyncio.run(
        PurgeExpiredNotificationsUseCase(
            cast(NotificationRepository, notifications), lambda: NOW
        ).execute()
    )

    assert deleted == 3
    assert notifications.cutoffs == [NOW]
