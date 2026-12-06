import asyncio
from collections.abc import Collection, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.push import PushDeliveryReport, PushNotification, PushProvider
from app.modules.notifications.application.use_cases.retry_deliveries import (
    RetryDeliveriesUseCase,
)
from app.modules.notifications.domain.entities import (
    DeviceToken,
    DueDelivery,
    NotificationRecord,
    NotificationTarget,
)
from app.modules.notifications.domain.enums import (
    AttemptStatus,
    DeliveryStatus,
    NotDeliveredReason,
    NotificationTargetType,
    NotificationType,
    PushPermission,
)
from app.modules.notifications.domain.interfaces.integrations import PushTokenCipher
from app.modules.notifications.domain.interfaces.repositories import (
    DeliveryRepository,
    NotificationRepository,
    PushTokenRepository,
)

FIRST_TRY = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def _record(status: DeliveryStatus = DeliveryStatus.SENDING) -> NotificationRecord:
    return NotificationRecord(
        id=uuid4(),
        user_id=uuid4(),
        type=NotificationType.WAITLIST_PROMOTED,
        variant=None,
        params={"event_title": "Run club"},
        event_id=None,
        target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=uuid4()),
        delivery_status=status,
        held_until=None,
    )


def _due(
    attempt_count: int,
    token: str = "token",
    record: NotificationRecord | None = None,
    permission: PushPermission = PushPermission.GRANTED,
) -> DueDelivery:
    return DueDelivery(
        id=uuid4(),
        attempt_count=attempt_count,
        first_try_at=FIRST_TRY,
        device=DeviceToken(
            id=uuid4(),
            token_ciphertext=token.encode(),
            language="en",
            permission=permission,
            session_id=uuid4(),
        ),
        notification=record or _record(),
    )


class _Notifications:
    def __init__(self) -> None:
        self.outcomes: list[tuple[UUID, DeliveryStatus, NotDeliveredReason | None]] = []

    async def set_outcome(
        self,
        notification_id: UUID,
        status: DeliveryStatus,
        reason: NotDeliveredReason | None,
        *,
        now: datetime,
    ) -> None:
        self.outcomes.append((notification_id, status, reason))


class _Deliveries:
    def __init__(self, due: list[DueDelivery], others: Sequence[AttemptStatus] = ()) -> None:
        self._due = due
        self._others = list(others)
        self.attempts: dict[UUID, dict[str, Any]] = {}

    async def lock_due(self, now: datetime, limit: int) -> list[DueDelivery]:
        return self._due

    async def record_attempt(self, delivery_id: UUID, **values: Any) -> None:
        self.attempts[delivery_id] = values

    async def list_statuses(
        self, notification_ids: Sequence[UUID]
    ) -> dict[UUID, list[AttemptStatus]]:
        statuses: dict[UUID, list[AttemptStatus]] = {
            item: list(self._others) for item in notification_ids
        }
        for delivery in self._due:
            attempt = self.attempts.get(delivery.id)
            if attempt is not None:
                statuses[delivery.notification.id].append(attempt["status"])
        return statuses


class _Tokens:
    def __init__(self) -> None:
        self.deleted: list[UUID] = []

    async def delete_by_id(self, token_id: UUID) -> None:
        self.deleted.append(token_id)


class _Push:
    def __init__(self, *, rejected: Collection[str] = (), down: bool = False) -> None:
        self._rejected = set(rejected)
        self._down = down
        self.sent: list[PushNotification] = []

    async def send(self, notification: PushNotification) -> PushDeliveryReport:
        if self._down:
            raise DependencyUnavailableError("push")
        self.sent.append(notification)
        [token] = notification.device_tokens
        if token in self._rejected:
            return PushDeliveryReport(accepted_count=0, rejected_tokens=(token,))
        return PushDeliveryReport(accepted_count=1)


class _Cipher:
    def encrypt(self, token: str) -> bytes:
        return token.encode()

    def decrypt(self, ciphertext: bytes) -> str:
        return ciphertext.decode()


def _retry(
    deliveries: _Deliveries, push: _Push, now: datetime
) -> tuple[int, _Notifications, _Tokens]:
    notifications, tokens = _Notifications(), _Tokens()
    count = asyncio.run(
        RetryDeliveriesUseCase(
            cast(NotificationRepository, notifications),
            cast(DeliveryRepository, deliveries),
            cast(PushTokenRepository, tokens),
            cast(PushProvider, push),
            cast(PushTokenCipher, _Cipher()),
            lambda: now,
        ).execute()
    )
    return count, notifications, tokens


def test_a_successful_retry_delivers_the_notification() -> None:
    due = _due(1)
    deliveries = _Deliveries([due])

    count, notifications, _ = _retry(deliveries, _Push(), FIRST_TRY + timedelta(minutes=1))

    assert count == 1
    assert deliveries.attempts[due.id]["status"] is AttemptStatus.SENT
    assert deliveries.attempts[due.id]["attempt_count"] == 2
    assert notifications.outcomes == [(due.notification.id, DeliveryStatus.DELIVERED, None)]


def test_failed_retries_are_spaced_four_then_ten_minutes_from_the_first_try() -> None:
    second, third = _due(1), _due(2)
    deliveries = _Deliveries([second, third])

    _, notifications, _ = _retry(deliveries, _Push(down=True), FIRST_TRY + timedelta(minutes=4))

    assert deliveries.attempts[second.id]["next_attempt_at"] == FIRST_TRY + timedelta(minutes=4)
    assert deliveries.attempts[second.id]["attempt_count"] == 2
    assert deliveries.attempts[third.id]["next_attempt_at"] == FIRST_TRY + timedelta(minutes=10)
    assert deliveries.attempts[third.id]["status"] is AttemptStatus.FAILED
    assert deliveries.attempts[third.id]["last_error_code"] == "provider_unavailable"
    assert notifications.outcomes == []


def test_the_fourth_failed_attempt_is_abandoned_and_the_item_not_delivered() -> None:
    last = _due(3)
    deliveries = _Deliveries([last])

    _, notifications, _ = _retry(deliveries, _Push(down=True), FIRST_TRY + timedelta(minutes=10))

    attempt = deliveries.attempts[last.id]
    assert attempt["status"] is AttemptStatus.ABANDONED
    assert attempt["attempt_count"] == 4
    assert attempt["next_attempt_at"] is None
    assert notifications.outcomes == [
        (last.notification.id, DeliveryStatus.NOT_DELIVERED, NotDeliveredReason.RETRIES_EXHAUSTED)
    ]


def test_an_abandoned_device_does_not_undo_a_delivery_to_another_one() -> None:
    last = _due(3, record=_record(DeliveryStatus.DELIVERED))
    deliveries = _Deliveries([last], others=[AttemptStatus.SENT])

    _, notifications, _ = _retry(deliveries, _Push(down=True), FIRST_TRY + timedelta(minutes=10))

    assert deliveries.attempts[last.id]["status"] is AttemptStatus.ABANDONED
    assert notifications.outcomes == []


def test_a_token_rejected_on_retry_is_deleted() -> None:
    due = _due(1, token="token-gone")
    deliveries = _Deliveries([due])

    _, notifications, tokens = _retry(
        deliveries, _Push(rejected=["token-gone"]), FIRST_TRY + timedelta(minutes=1)
    )

    assert tokens.deleted == [due.device.id]
    assert notifications.outcomes == [
        (due.notification.id, DeliveryStatus.NOT_DELIVERED, NotDeliveredReason.INVALID_TOKEN)
    ]


def test_a_dropped_or_re_pending_item_or_a_device_turned_off_is_abandoned_without_a_push() -> None:
    dropped = _due(1, record=_record(DeliveryStatus.DROPPED))
    merged = _due(1, record=_record(DeliveryStatus.PENDING))
    denied = _due(1, permission=PushPermission.DENIED)
    push = _Push()
    deliveries = _Deliveries([dropped, merged, denied])

    _, notifications, _ = _retry(deliveries, push, FIRST_TRY + timedelta(minutes=1))

    assert push.sent == []
    settled = {notification_id for notification_id, _, _ in notifications.outcomes}
    assert settled.isdisjoint({dropped.notification.id, merged.notification.id})
    assert deliveries.attempts[dropped.id]["status"] is AttemptStatus.ABANDONED
    assert deliveries.attempts[merged.id]["status"] is AttemptStatus.ABANDONED
    assert deliveries.attempts[denied.id]["attempt_count"] == 1


def test_nothing_due_does_nothing() -> None:
    count, notifications, _ = _retry(_Deliveries([]), _Push(), FIRST_TRY)

    assert count == 0
    assert notifications.outcomes == []


def test_a_token_deleted_in_this_run_is_not_pushed_again() -> None:
    first = _due(1, token="token-gone")
    second = DueDelivery(
        id=uuid4(),
        attempt_count=1,
        first_try_at=FIRST_TRY,
        device=first.device,
        notification=_record(),
    )
    push = _Push(rejected=["token-gone"])

    _, _, tokens = _retry(_Deliveries([first, second]), push, FIRST_TRY + timedelta(minutes=1))

    assert len(push.sent) == 1
    assert tokens.deleted == [first.device.id]
