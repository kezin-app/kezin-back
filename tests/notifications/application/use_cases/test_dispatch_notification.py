import asyncio
from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.contracts.accounts import AccountReader, AccountStatus, AccountSummary
from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.push import PushDeliveryReport, PushNotification, PushProvider
from app.modules.notifications.application.use_cases.dispatch_notification import (
    DispatchNotificationUseCase,
)
from app.modules.notifications.domain.entities import (
    DeviceLanguage,
    DeviceToken,
    NotificationRecord,
    NotificationTarget,
)
from app.modules.notifications.domain.enums import (
    AttemptStatus,
    DeliveryStatus,
    NotDeliveredReason,
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
    PushPermission,
)
from app.modules.notifications.domain.exceptions import PushTokenKeyUnknownError
from app.modules.notifications.domain.interfaces.integrations import PushTokenCipher
from app.modules.notifications.domain.interfaces.repositories import (
    DeliveryRepository,
    NotificationRepository,
    PushTokenRepository,
)

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
USER = uuid4()


def _record(status: DeliveryStatus = DeliveryStatus.PENDING) -> NotificationRecord:
    return NotificationRecord(
        id=uuid4(),
        user_id=USER,
        type=NotificationType.JOIN_REQUEST_DECIDED,
        variant=NotificationVariant.APPROVED,
        params={"event_title": "Board games"},
        event_id=None,
        target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=uuid4()),
        delivery_status=status,
        held_until=None,
    )


def _device(
    token: str,
    language: DeviceLanguage = "ru",
    permission: PushPermission = PushPermission.GRANTED,
    session_id: UUID | None = None,
) -> DeviceToken:
    return DeviceToken(
        id=uuid4(),
        token_ciphertext=token.encode(),
        language=language,
        permission=permission,
        session_id=session_id or uuid4(),
    )


class Notifications:
    def __init__(self, record: NotificationRecord | None) -> None:
        self.record = record
        self.outcomes: list[tuple[DeliveryStatus, NotDeliveredReason | None]] = []

    async def lock(self, notification_id: UUID) -> NotificationRecord | None:
        return self.record

    async def set_outcome(
        self,
        notification_id: UUID,
        status: DeliveryStatus,
        reason: NotDeliveredReason | None,
        *,
        now: datetime,
    ) -> None:
        self.outcomes.append((status, reason))


class Deliveries:
    def __init__(self) -> None:
        self.added: list[dict[str, Any]] = []
        self.abandoned: list[UUID] = []

    async def add(self, **values: Any) -> None:
        self.added.append(values)

    async def abandon_failed(self, notification_id: UUID) -> None:
        self.abandoned.append(notification_id)


class Tokens:
    def __init__(self, devices: list[DeviceToken]) -> None:
        self.devices = devices
        self.deleted: list[UUID] = []

    async def list_devices(self, user_id: UUID) -> list[DeviceToken]:
        return self.devices

    async def delete_by_id(self, token_id: UUID) -> None:
        self.deleted.append(token_id)


class Accounts:
    def __init__(self, status: AccountStatus | None = "active") -> None:
        self._status = status

    async def get_account_summary(self, user_id: UUID) -> AccountSummary | None:
        if self._status is None:
            return None
        return AccountSummary(
            user_id=user_id,
            role="user",
            status=self._status,
            status_until=None,
            status_reason_code=None,
            status_case_id=None,
            deletion_due_on=None,
            authorization_version=1,
        )


class Push:
    def __init__(self, *, rejected: Collection[str] = (), down: Collection[str] = ()) -> None:
        self.sent: list[PushNotification] = []
        self._rejected = set(rejected)
        self._down = set(down)

    async def send(self, notification: PushNotification) -> PushDeliveryReport:
        [token] = notification.device_tokens
        if token in self._down:
            raise DependencyUnavailableError("push")
        self.sent.append(notification)
        if token in self._rejected:
            return PushDeliveryReport(accepted_count=0, rejected_tokens=(token,))
        return PushDeliveryReport(accepted_count=1)


class Cipher:
    def encrypt(self, token: str) -> bytes:
        return token.encode()

    def decrypt(self, ciphertext: bytes) -> str:
        if ciphertext.startswith(b"broken"):
            raise ValueError("does not authenticate")
        if ciphertext.startswith(b"nokey"):
            raise PushTokenKeyUnknownError("unknown key")
        return ciphertext.decode()


def _dispatch(
    record: NotificationRecord | None,
    devices: list[DeviceToken],
    *,
    push: Push | None = None,
    accounts: Accounts | None = None,
    excluded_session_id: UUID | None = None,
) -> tuple[DeliveryStatus | None, Notifications, Deliveries, Tokens, Push]:
    notifications, deliveries, tokens = Notifications(record), Deliveries(), Tokens(devices)
    push = push or Push()
    status = asyncio.run(
        DispatchNotificationUseCase(
            cast(NotificationRepository, notifications),
            cast(DeliveryRepository, deliveries),
            cast(PushTokenRepository, tokens),
            cast(AccountReader, accounts or Accounts()),
            cast(PushProvider, push),
            cast(PushTokenCipher, Cipher()),
            lambda: NOW,
        ).execute(record.id if record else uuid4(), excluded_session_id)
    )
    return status, notifications, deliveries, tokens, push


def test_each_usable_device_gets_its_own_push_in_its_own_language() -> None:
    record = _record()
    ru, kk = _device("token-ru", "ru"), _device("token-kk", "kk")

    status, notifications, deliveries, _, push = _dispatch(record, [ru, kk])

    assert status is DeliveryStatus.DELIVERED
    assert notifications.outcomes == [(DeliveryStatus.DELIVERED, None)]
    assert [item.device_tokens for item in push.sent] == [("token-ru",), ("token-kk",)]
    assert push.sent[0].title != push.sent[1].title
    for sent in push.sent:
        assert sent.collapse_key == str(record.id)
        assert sent.notification_type == "join_request_decided"
        assert str(USER) not in "".join(sent.payload.values())
    assert [(item["push_token_id"], item["status"]) for item in deliveries.added] == [
        (ru.id, AttemptStatus.SENT),
        (kk.id, AttemptStatus.SENT),
    ]
    assert deliveries.abandoned == [record.id]


def test_a_denied_device_is_skipped() -> None:
    denied = _device("token-denied", permission=PushPermission.DENIED)
    granted = _device("token-ok", permission=PushPermission.PROVISIONAL)

    status, _, deliveries, _, push = _dispatch(_record(), [denied, granted])

    assert status is DeliveryStatus.DELIVERED
    assert [item.device_tokens for item in push.sent] == [("token-ok",)]
    assert [item["push_token_id"] for item in deliveries.added] == [granted.id]


@pytest.mark.parametrize(
    ("devices", "reason"),
    [
        ([], NotDeliveredReason.NO_TOKEN),
        ([_device("token", permission=PushPermission.DENIED)], NotDeliveredReason.PERMISSION_OFF),
    ],
)
def test_without_a_usable_device_the_item_is_not_delivered(
    devices: list[DeviceToken], reason: NotDeliveredReason
) -> None:
    status, notifications, deliveries, _, push = _dispatch(_record(), devices)

    assert status is DeliveryStatus.NOT_DELIVERED
    assert notifications.outcomes == [(DeliveryStatus.NOT_DELIVERED, reason)]
    assert push.sent == []
    assert deliveries.added == []


def test_a_rejected_or_undecryptable_token_is_deleted() -> None:
    rejected, broken = _device("token-gone"), _device("broken-token")

    status, notifications, deliveries, tokens, _ = _dispatch(
        _record(), [rejected, broken], push=Push(rejected=["token-gone"])
    )

    assert status is DeliveryStatus.NOT_DELIVERED
    assert notifications.outcomes == [
        (DeliveryStatus.NOT_DELIVERED, NotDeliveredReason.INVALID_TOKEN)
    ]
    assert tokens.deleted == [rejected.id, broken.id]
    assert deliveries.added == []


def test_a_provider_outage_is_a_failed_attempt_retried_after_one_minute() -> None:
    down, ok = _device("token-down"), _device("token-ok")

    status, _, deliveries, _, _ = _dispatch(_record(), [down], push=Push(down=["token-down"]))

    assert status is DeliveryStatus.SENDING
    [failed] = deliveries.added
    assert failed["status"] is AttemptStatus.FAILED
    assert failed["next_attempt_at"] == NOW + timedelta(minutes=1)
    assert failed["last_error_code"] == "provider_unavailable"

    status, _, _, _, _ = _dispatch(_record(), [down, ok], push=Push(down=["token-down"]))
    assert status is DeliveryStatus.DELIVERED


@pytest.mark.parametrize(
    "record",
    [
        None,
        _record(DeliveryStatus.HELD),
        _record(DeliveryStatus.DROPPED),
        _record(DeliveryStatus.DELIVERED),
        _record(DeliveryStatus.SENDING),
    ],
)
def test_a_gone_or_not_pending_notification_is_left_alone(
    record: NotificationRecord | None,
) -> None:
    status, notifications, _, _, push = _dispatch(record, [_device("token")])

    assert status is None
    assert notifications.outcomes == []
    assert push.sent == []


@pytest.mark.parametrize("account_status", [None, "suspended", "banned", "deleted"])
def test_a_user_who_is_no_longer_active_gets_no_push(account_status: AccountStatus | None) -> None:
    status, notifications, _, _, push = _dispatch(
        _record(), [_device("token")], accounts=Accounts(account_status)
    )

    assert status is None
    assert notifications.outcomes == []
    assert push.sent == []


def test_a_token_under_an_unknown_key_is_kept_and_retried() -> None:
    device = _device("nokey-token")

    status, _, deliveries, tokens, push = _dispatch(_record(), [device])

    assert status is DeliveryStatus.SENDING
    assert tokens.deleted == []
    assert push.sent == []
    [failed] = deliveries.added
    assert failed["status"] is AttemptStatus.FAILED
    assert failed["last_error_code"] == "token_key_unknown"


def _security_record(variant: NotificationVariant) -> NotificationRecord:
    return replace(_record(), type=NotificationType.ACCOUNT_SECURITY, variant=variant, params={})


def test_the_device_of_the_excluded_session_gets_no_push() -> None:
    new_session = uuid4()
    new_device = _device("token-new", session_id=new_session)
    old_device = _device("token-old")

    status, _, deliveries, _, push = _dispatch(
        _security_record(NotificationVariant.NEW_SIGN_IN),
        [new_device, old_device],
        excluded_session_id=new_session,
    )

    assert status is DeliveryStatus.DELIVERED
    assert [item.device_tokens for item in push.sent] == [("token-old",)]
    assert [item["push_token_id"] for item in deliveries.added] == [old_device.id]


def test_only_the_excluded_device_means_no_token() -> None:
    session_id = uuid4()

    status, notifications, _, _, push = _dispatch(
        _security_record(NotificationVariant.NEW_SIGN_IN),
        [_device("token", session_id=session_id)],
        excluded_session_id=session_id,
    )

    assert status is DeliveryStatus.NOT_DELIVERED
    assert notifications.outcomes == [(DeliveryStatus.NOT_DELIVERED, NotDeliveredReason.NO_TOKEN)]
    assert push.sent == []


def test_deletion_confirmed_still_reaches_an_account_pending_deletion() -> None:
    status, _, _, _, push = _dispatch(
        _security_record(NotificationVariant.DELETION_CONFIRMED),
        [_device("token")],
        accounts=Accounts("deletion_requested"),
    )

    assert status is DeliveryStatus.DELIVERED
    assert len(push.sent) == 1


def test_other_types_skip_an_account_pending_deletion() -> None:
    status, _, _, _, push = _dispatch(
        _security_record(NotificationVariant.SIGNED_OUT_ELSEWHERE),
        [_device("token")],
        accounts=Accounts("deletion_requested"),
    )

    assert status is None
    assert push.sent == []
