import logging
from uuid import UUID

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.integrations.push import PushProvider
from app.modules.notifications.application.dto import DeviceSendResult
from app.modules.notifications.application.operations.send_to_device_operation import (
    send_to_device,
)
from app.modules.notifications.domain.enums import AttemptStatus, DeliveryStatus, PushPermission
from app.modules.notifications.domain.interfaces.integrations import PushTokenCipher
from app.modules.notifications.domain.interfaces.repositories import (
    DeliveryRepository,
    NotificationRepository,
    PushTokenRepository,
)
from app.modules.notifications.domain.rules.catalog import accepts_recipient_status
from app.modules.notifications.domain.rules.delivery import (
    DeliveryOutcome,
    next_attempt_at,
    outcome_of_attempts,
    outcome_without_device,
)

logger = logging.getLogger(__name__)


class DispatchNotificationUseCase:
    """`notifications.dispatch` (`notifications.md` §7; BRQ-10 S1, A1, A5, R5): re-reads the
    notification, pushes it once to every device whose permission is not denied and records one
    delivery per device. Runs in the job's transaction; the worker commits."""

    def __init__(
        self,
        notifications: NotificationRepository,
        deliveries: DeliveryRepository,
        tokens: PushTokenRepository,
        accounts: AccountReader,
        push: PushProvider,
        cipher: PushTokenCipher,
        clock: Clock,
    ) -> None:
        self._notifications = notifications
        self._deliveries = deliveries
        self._tokens = tokens
        self._accounts = accounts
        self._push = push
        self._cipher = cipher
        self._clock = clock

    async def execute(
        self, notification_id: UUID, excluded_session_id: UUID | None = None
    ) -> DeliveryStatus | None:
        """The new delivery status, or None when the notification no longer needs a push
        (gone, dropped, held, already pushed, or its user is no longer active). The device of
        `excluded_session_id` gets no push (story 20-7)."""
        record = await self._notifications.lock(notification_id)
        if record is None or record.delivery_status is not DeliveryStatus.PENDING:
            return None
        summary = await self._accounts.get_account_summary(record.user_id)
        if summary is None or not accepts_recipient_status(
            record.type, record.variant, summary.status
        ):
            return None
        now = self._clock()
        devices = [
            device
            for device in await self._tokens.list_devices(record.user_id)
            if device.session_id != excluded_session_id
        ]
        usable = [device for device in devices if device.permission is not PushPermission.DENIED]
        if not usable:
            return await self._settle(
                notification_id, outcome_without_device(has_tokens=bool(devices))
            )
        await self._deliveries.abandon_failed(notification_id)
        attempts: list[AttemptStatus] = []
        for device in usable:
            result = await send_to_device(record, device, push=self._push, cipher=self._cipher)
            if result is DeviceSendResult.INVALID_TOKEN:
                await self._tokens.delete_by_id(device.id)
                continue
            status = AttemptStatus.SENT if result is DeviceSendResult.SENT else AttemptStatus.FAILED
            await self._deliveries.add(
                notification_id=notification_id,
                push_token_id=device.id,
                status=status,
                next_attempt_at=next_attempt_at(now, 1) if result.is_failure else None,
                last_error_code=result.value if result.is_failure else None,
                now=now,
            )
            attempts.append(status)
        return await self._settle(notification_id, outcome_of_attempts(attempts))

    async def _settle(self, notification_id: UUID, outcome: DeliveryOutcome) -> DeliveryStatus:
        await self._notifications.set_outcome(
            notification_id, outcome.status, outcome.reason, now=self._clock()
        )
        logger.info(
            "notifications_dispatched notification_id=%s status=%s reason=%s",
            notification_id,
            outcome.status,
            outcome.reason,
        )
        return outcome.status
