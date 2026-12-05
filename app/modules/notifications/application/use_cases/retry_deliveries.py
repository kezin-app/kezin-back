import logging
from datetime import datetime
from uuid import UUID

from app.common.clock import Clock
from app.common.integrations.push import PushProvider
from app.modules.notifications.application.dto import DeviceSendResult
from app.modules.notifications.application.operations.send_to_device_operation import (
    send_to_device,
)
from app.modules.notifications.domain.entities import DueDelivery
from app.modules.notifications.domain.enums import AttemptStatus, DeliveryStatus, PushPermission
from app.modules.notifications.domain.interfaces.integrations import PushTokenCipher
from app.modules.notifications.domain.interfaces.repositories import (
    DeliveryRepository,
    NotificationRepository,
    PushTokenRepository,
)
from app.modules.notifications.domain.rules.delivery import next_attempt_at, outcome_of_attempts

logger = logging.getLogger(__name__)

RETRY_BATCH_LIMIT = 200
_NO_RETRY = frozenset({DeliveryStatus.DROPPED, DeliveryStatus.HELD, DeliveryStatus.PENDING})


class RetryDeliveriesUseCase:
    """`notifications.retry_deliveries` (`notifications.md` §7; BRQ-10 A5; D-20): retries due
    `failed` deliveries at +1, +4 and +10 minutes from the first try and abandons the fourth
    failure, then settles each touched notification that is still `sending`."""

    def __init__(
        self,
        notifications: NotificationRepository,
        deliveries: DeliveryRepository,
        tokens: PushTokenRepository,
        push: PushProvider,
        cipher: PushTokenCipher,
        clock: Clock,
    ) -> None:
        self._notifications = notifications
        self._deliveries = deliveries
        self._tokens = tokens
        self._push = push
        self._cipher = cipher
        self._clock = clock

    async def execute(self) -> int:
        """The number of deliveries retried in this run."""
        now = self._clock()
        due = await self._deliveries.lock_due(now, RETRY_BATCH_LIMIT)
        touched = {delivery.notification.id: delivery.notification for delivery in due}
        deleted_tokens: set[UUID] = set()
        for delivery in due:
            if delivery.device.id in deleted_tokens:
                continue
            if not await self._retry(delivery, now):
                deleted_tokens.add(delivery.device.id)
        statuses = await self._deliveries.list_statuses(list(touched))
        for notification_id, record in touched.items():
            if record.delivery_status is not DeliveryStatus.SENDING:
                continue
            outcome = outcome_of_attempts(statuses[notification_id])
            if outcome.status is not DeliveryStatus.SENDING:
                await self._notifications.set_outcome(
                    notification_id, outcome.status, outcome.reason, now=now
                )
        if due:
            logger.info("notifications_deliveries_retried count=%d", len(due))
        return len(due)

    async def _retry(self, delivery: DueDelivery, now: datetime) -> bool:
        """False when the device token was deleted as invalid."""
        attempt_count = delivery.attempt_count + 1
        if (
            delivery.notification.delivery_status in _NO_RETRY
            or delivery.device.permission is PushPermission.DENIED
        ):
            await self._abandon(delivery, attempt_count - 1, "not_retried", now)
            return True
        result = await send_to_device(
            delivery.notification, delivery.device, push=self._push, cipher=self._cipher
        )
        if result is DeviceSendResult.INVALID_TOKEN:
            await self._tokens.delete_by_id(delivery.device.id)
            return False
        if result is DeviceSendResult.SENT:
            await self._deliveries.record_attempt(
                delivery.id,
                status=AttemptStatus.SENT,
                attempt_count=attempt_count,
                next_attempt_at=None,
                last_error_code=None,
                now=now,
            )
            return True
        next_at = next_attempt_at(delivery.first_try_at, attempt_count)
        if next_at is None:
            await self._abandon(delivery, attempt_count, result.value, now)
            return True
        await self._deliveries.record_attempt(
            delivery.id,
            status=AttemptStatus.FAILED,
            attempt_count=attempt_count,
            next_attempt_at=next_at,
            last_error_code=result.value,
            now=now,
        )
        return True

    async def _abandon(
        self, delivery: DueDelivery, attempt_count: int, error_code: str, now: datetime
    ) -> None:
        await self._deliveries.record_attempt(
            delivery.id,
            status=AttemptStatus.ABANDONED,
            attempt_count=attempt_count,
            next_attempt_at=None,
            last_error_code=error_code,
            now=now,
        )
        logger.warning(
            "notifications_delivery_abandoned delivery_id=%s notification_id=%s attempts=%d",
            delivery.id,
            delivery.notification.id,
            attempt_count,
        )
