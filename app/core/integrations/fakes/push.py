import logging

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.push import PushDeliveryReport, PushNotification

logger = logging.getLogger(__name__)


class LoggingPushProvider:
    """Development and test stand-in for the push vendor: logs the minimized notification.

    Device tokens and payload values are never logged; every token counts as accepted.
    `fail=True` (tests only) simulates an outage: every send raises the port's failure.
    """

    def __init__(self, *, fail: bool = False) -> None:
        self._fail = fail

    async def send(self, notification: PushNotification) -> PushDeliveryReport:
        if self._fail:
            raise DependencyUnavailableError("push")
        logger.info(
            "fake_push_sent device_count=%d notification_type=%s payload_keys=%s",
            len(notification.device_tokens),
            notification.notification_type,
            ",".join(sorted(notification.payload)),
        )
        return PushDeliveryReport(accepted_count=len(notification.device_tokens))
