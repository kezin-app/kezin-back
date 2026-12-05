import logging

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.push import PushProvider
from app.modules.notifications.application.dto import DeviceSendResult
from app.modules.notifications.application.mappers.push_notification_mapper import (
    to_push_notification,
)
from app.modules.notifications.application.mappers.push_payload_mapper import to_push_payload
from app.modules.notifications.domain.entities import DeviceToken, NotificationRecord
from app.modules.notifications.domain.exceptions import PushTokenKeyUnknownError
from app.modules.notifications.domain.interfaces.integrations import PushTokenCipher

logger = logging.getLogger(__name__)


async def send_to_device(
    notification: NotificationRecord,
    device: DeviceToken,
    *,
    push: PushProvider,
    cipher: PushTokenCipher,
) -> DeviceSendResult:
    """One push of the notification to one device, in the device language (BRQ-10 R5). A
    provider outage is a failed attempt, never an error of the run (A5); a token the provider
    rejects, or one that no longer decrypts, is invalid. The token is never logged."""
    try:
        token = cipher.decrypt(device.token_ciphertext)
    except PushTokenKeyUnknownError:
        logger.error("notifications_push_token_key_unknown token_id=%s", device.id)
        return DeviceSendResult.TOKEN_KEY_UNKNOWN
    except ValueError:
        logger.warning("notifications_push_token_undecryptable token_id=%s", device.id)
        return DeviceSendResult.INVALID_TOKEN
    payload = to_push_payload(
        notification.id,
        notification.type,
        notification.variant,
        notification.params,
        notification.target,
        device.language,
    )
    try:
        report = await push.send(to_push_notification(payload, token))
    except DependencyUnavailableError:
        logger.warning(
            "notifications_push_failed notification_id=%s token_id=%s cause=provider_unavailable",
            notification.id,
            device.id,
        )
        return DeviceSendResult.PROVIDER_UNAVAILABLE
    if token in report.rejected_tokens:
        return DeviceSendResult.INVALID_TOKEN
    if report.accepted_count >= 1:
        return DeviceSendResult.SENT
    return DeviceSendResult.NOT_ACCEPTED
