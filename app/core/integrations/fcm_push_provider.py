"""FCM HTTP v1 adapter of the push port (CAP-6; AD-12; BRQ-10 S1, A5, 4.9; BRQ-13 A2).

One message per device token, sent with `messaging.send_each_async`. Android and iOS (through
FCM's APNs bridge) and staff browsers (web push) receive the same minimized notification. Only
workers build this adapter; the API process never imports firebase-admin (D-E20-1).
"""

import base64
import hashlib
import logging
import threading
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from firebase_admin import App, credentials, get_app, initialize_app, messaging
from firebase_admin.exceptions import FirebaseError, InvalidArgumentError

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.push import PushDeliveryReport, PushNotification

logger = logging.getLogger(__name__)

FCM_APP_NAME: Final = "kezin-push"
FCM_MAX_MESSAGES_PER_CALL: Final = 500
_PUSH_DEPENDENCY: Final = "push"
_WEBPUSH_TOPIC_MAX_LENGTH: Final = 32
_APNS_COLLAPSE_ID_MAX_BYTES: Final = 64
_INVALID_TOKEN_ERRORS: Final = (messaging.UnregisteredError, InvalidArgumentError)

_app_lock = threading.Lock()

# Clients register FCM registration tokens (`getToken`), which FCM HTTP v1 targets by `token`;
# firebase-admin 7.8 marks that field deprecated in favor of installation ids (D-NTF-6-3).
warnings.filterwarnings(
    "ignore", message="Message.token is deprecated", category=DeprecationWarning
)


@dataclass(frozen=True, slots=True)
class FcmSettings:
    credentials_file: str
    project_id: str
    http_timeout_seconds: float


@dataclass(frozen=True, slots=True)
class _SendOutcome:
    accepted_count: int
    rejected_tokens: tuple[str, ...]
    failure_codes: tuple[str, ...]


class FcmPushProvider:
    """`PushProvider` over firebase-admin. Device tokens are never logged.

    A token FCM answers `UNREGISTERED` or `INVALID_ARGUMENT` for is reported in `rejected_tokens`.
    When no token was accepted and any send failed for another reason (transport, timeout, quota,
    authentication, server error), the send raises `DependencyUnavailableError("push")` so the job
    retries; partial acceptance is a delivery.
    """

    def __init__(self, settings: FcmSettings) -> None:
        self._settings = settings

    async def send(self, notification: PushNotification) -> PushDeliveryReport:
        if not notification.device_tokens:
            return PushDeliveryReport(accepted_count=0)
        app = self._app()
        outcome = await self._send_all(app, notification)
        if outcome.failure_codes and outcome.accepted_count == 0:
            logger.warning(
                "push_send_failed dependency=fcm notification_type=%s device_count=%d codes=%s",
                notification.notification_type,
                len(notification.device_tokens),
                ",".join(sorted(set(outcome.failure_codes))),
            )
            raise DependencyUnavailableError(_PUSH_DEPENDENCY)
        logger.info(
            "push_sent dependency=fcm notification_type=%s device_count=%d accepted=%d "
            "rejected=%d failed=%d",
            notification.notification_type,
            len(notification.device_tokens),
            outcome.accepted_count,
            len(outcome.rejected_tokens),
            len(outcome.failure_codes),
        )
        return PushDeliveryReport(
            accepted_count=outcome.accepted_count, rejected_tokens=outcome.rejected_tokens
        )

    def _app(self) -> App:
        with _app_lock:
            try:
                return get_app(FCM_APP_NAME)
            except ValueError:
                return self._initialize_app()

    def _initialize_app(self) -> App:
        options: dict[str, object] = {"httpTimeout": self._settings.http_timeout_seconds}
        if self._settings.project_id:
            options["projectId"] = self._settings.project_id
        try:
            credential = credentials.Certificate(self._settings.credentials_file)
        except (OSError, ValueError) as error:
            logger.error("push_credentials_unusable dependency=fcm cause=%s", type(error).__name__)
            raise DependencyUnavailableError(_PUSH_DEPENDENCY) from None
        return initialize_app(credential, options, name=FCM_APP_NAME)

    async def _send_all(self, app: App, notification: PushNotification) -> _SendOutcome:
        tokens = notification.device_tokens
        accepted_count = 0
        rejected: list[str] = []
        failure_codes: list[str] = []
        for start in range(0, len(tokens), FCM_MAX_MESSAGES_PER_CALL):
            chunk = tokens[start : start + FCM_MAX_MESSAGES_PER_CALL]
            responses = await _send_chunk(app, [to_fcm_message(notification, t) for t in chunk])
            for token, response in zip(chunk, responses, strict=True):
                if response.success:
                    accepted_count += 1
                elif isinstance(response.exception, _INVALID_TOKEN_ERRORS):
                    rejected.append(token)
                else:
                    failure_codes.append(_error_code(response.exception))
        return _SendOutcome(accepted_count, tuple(rejected), tuple(failure_codes))


async def _send_chunk(
    app: App, messages: list[messaging.Message]
) -> Sequence[messaging.SendResponse]:
    try:
        batch = await messaging.send_each_async(messages, app=app)
    except (FirebaseError, ValueError) as error:
        logger.warning(
            "push_send_failed dependency=fcm device_count=%d cause=%s",
            len(messages),
            type(error).__name__,
        )
        raise DependencyUnavailableError(_PUSH_DEPENDENCY) from None
    return batch.responses


def _error_code(error: object) -> str:
    if isinstance(error, FirebaseError):
        return str(error.code)
    return type(error).__name__


def to_fcm_message(notification: PushNotification, token: str) -> messaging.Message:
    """The FCM message of one device: the visible title and body, the minimized data, and the
    collapse key on every platform (Android `collapse_key`, APNs `apns-collapse-id`, web push
    `Topic`). Without a title and body the message is data only."""
    collapse_key = notification.collapse_key
    has_text = bool(notification.title or notification.body)
    return messaging.Message(
        token=token,
        data=dict(notification.payload),
        notification=(
            messaging.Notification(title=notification.title, body=notification.body)
            if has_text
            else None
        ),
        android=messaging.AndroidConfig(priority="high", collapse_key=collapse_key),
        apns=messaging.APNSConfig(headers=_apns_headers(collapse_key)),
        webpush=messaging.WebpushConfig(
            headers=_webpush_headers(collapse_key),
            notification=(
                messaging.WebpushNotification(title=notification.title, body=notification.body)
                if has_text
                else None
            ),
        ),
    )


def _apns_headers(collapse_key: str | None) -> dict[str, str]:
    headers = {"apns-priority": "10", "apns-push-type": "alert"}
    if collapse_key and len(collapse_key.encode()) <= _APNS_COLLAPSE_ID_MAX_BYTES:
        headers["apns-collapse-id"] = collapse_key
    return headers


def _webpush_headers(collapse_key: str | None) -> dict[str, str]:
    headers = {"Urgency": "high"}
    if collapse_key:
        headers["Topic"] = webpush_topic(collapse_key)
    return headers


def webpush_topic(collapse_key: str) -> str:
    """Web push `Topic` allows at most 32 URL-safe base64 characters: a digest of the key."""
    digest = hashlib.sha256(collapse_key.encode()).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")[:_WEBPUSH_TOPIC_MAX_LENGTH]
