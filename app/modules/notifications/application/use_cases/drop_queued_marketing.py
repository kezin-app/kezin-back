from uuid import UUID

from app.modules.notifications.domain.interfaces.repositories import (
    DeliveryRepository,
    NotificationRepository,
)
from app.modules.notifications.domain.rules.account_notices import (
    QUEUED_STATUSES,
    withdraws_marketing,
)
from app.modules.notifications.domain.rules.catalog import MARKETING_TYPES


class DropQueuedMarketingUseCase:
    """`users.consent.changed` (story 20-7; BRQ-10 S2 step 4, AC7; BRQ-02 A6; D-E20-4): a C5
    withdrawal deletes the user's marketing items that no device has received yet (pending,
    held, or `sending` with retries due) and retires the due retries of marketing items another
    device already received, so nothing more is sent. The send-time gate stays
    `ConsentStatusReader` (story 20-11)."""

    def __init__(
        self, notifications: NotificationRepository, deliveries: DeliveryRepository
    ) -> None:
        self._notifications = notifications
        self._deliveries = deliveries

    async def execute(self, user_id: UUID, consent_type: str, granted: bool) -> int:
        """How many queued marketing items were dropped."""
        if not withdraws_marketing(consent_type, granted):
            return 0
        dropped = await self._notifications.delete_for_user_by_status(
            user_id, MARKETING_TYPES, QUEUED_STATUSES
        )
        await self._deliveries.abandon_failed_for_user(user_id, MARKETING_TYPES)
        return dropped
