import logging
from uuid import UUID

from app.common.contracts.accounts import AccountReader
from app.common.contracts.staff_credentials import StaffCredentialReader
from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.push import PushNotification, PushProvider
from app.modules.notifications.application.texts.notification_message_text import (
    NotificationTextError,
)
from app.modules.notifications.application.texts.staff_alert_message_text import (
    staff_alert_message_text,
)
from app.modules.notifications.domain.exceptions import PushTokenKeyUnknownError
from app.modules.notifications.domain.interfaces.integrations import PushTokenCipher
from app.modules.notifications.domain.interfaces.repositories import (
    StaffAlertRepository,
    StaffPushTokenRepository,
)
from app.modules.notifications.domain.rules.staff_alerts import (
    NO_EMAIL_ACCOUNT_STATES,
    WEB_PUSH_ALERT_TYPES,
)
from app.modules.notifications.domain.rules.staff_push_tokens import staff_web_push_data

logger = logging.getLogger(__name__)


class SendStaffWebPushUseCase:
    """`notifications.send_staff_web_push` (BRQ-13 A2, AC3, R7; NFR-11; Decision D-35): pushes
    the 80 % deadline alert to the web-push tokens of its recipients (the named staff member, or
    every staff account with one of its roles), one message per token, in the token's language.
    The message is data only: the alert title, `alert_id`, `object_type` and `object_id`. No
    quiet hours. A disabled account gets nothing. A token FCM rejects, or that no longer
    decrypts, is deleted. When no token accepted the push and a send failed, the job raises so
    the worker retries (deletions of this run roll back and repeat). Runs in the job's
    transaction; tokens are never logged."""

    def __init__(
        self,
        staff_alerts: StaffAlertRepository,
        tokens: StaffPushTokenRepository,
        accounts: AccountReader,
        staff_credentials: StaffCredentialReader,
        push: PushProvider,
        cipher: PushTokenCipher,
    ) -> None:
        self._staff_alerts = staff_alerts
        self._tokens = tokens
        self._accounts = accounts
        self._staff_credentials = staff_credentials
        self._push = push
        self._cipher = cipher

    async def execute(self, alert_id: UUID) -> int:
        """The number of pushes FCM accepted."""
        alert = await self._staff_alerts.get(alert_id)
        if alert is None or alert.alert_type not in WEB_PUSH_ALERT_TYPES:
            return 0
        if alert.recipient_user_id is not None:
            recipient_ids = [alert.recipient_user_id]
        else:
            recipient_ids = list(await self._accounts.list_staff_user_ids(alert.roles))
        if not recipient_ids:
            return 0
        states = await self._staff_credentials.get_staff_accounts(recipient_ids)
        active_ids = [
            user_id
            for user_id in recipient_ids
            if (state := states.get(user_id)) is not None
            and state.account_state not in NO_EMAIL_ACCOUNT_STATES
        ]
        devices = await self._tokens.list_for_users(active_ids)
        if not devices:
            logger.info("staff_web_push_no_token alert_id=%s", alert_id)
            return 0
        try:
            # Every title is rendered before the first message, so an alert is never half sent.
            titles = {
                language: staff_alert_message_text(alert.alert_type, alert.params, language).title
                for language in {device.language for device in devices}
            }
        except NotificationTextError:
            logger.exception(
                "staff_web_push_text_failed alert_id=%s alert_type=%s",
                alert_id,
                alert.alert_type,
            )
            return 0
        sent = failed = 0
        for device in devices:
            try:
                token = self._cipher.decrypt(device.token_ciphertext)
            except PushTokenKeyUnknownError:
                logger.error("staff_web_push_token_key_unknown token_id=%s", device.id)
                continue
            except ValueError:
                logger.warning("staff_web_push_token_undecryptable token_id=%s", device.id)
                await self._tokens.delete_by_id(device.id)
                continue
            message = PushNotification(
                device_tokens=(token,),
                notification_type=alert.alert_type.value,
                payload=staff_web_push_data(
                    titles[device.language], alert.id, alert.object_type, alert.object_id
                ),
            )
            try:
                report = await self._push.send(message)
            except DependencyUnavailableError:
                logger.warning(
                    "staff_web_push_failed alert_id=%s token_id=%s cause=provider_unavailable",
                    alert_id,
                    device.id,
                )
                failed += 1
                continue
            if token in report.rejected_tokens:
                await self._tokens.delete_by_id(device.id)
            elif report.accepted_count >= 1:
                sent += 1
        if sent == 0 and failed > 0:
            raise DependencyUnavailableError("push")
        logger.info("staff_web_push_sent alert_id=%s sent=%s failed=%s", alert_id, sent, failed)
        return sent
