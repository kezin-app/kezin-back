import logging
from uuid import UUID

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.contracts.staff_credentials import StaffCredentialReader
from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.email import EmailMessage, EmailProvider
from app.modules.notifications.application.texts.notification_message_text import (
    NotificationTextError,
)
from app.modules.notifications.application.texts.staff_alert_message_text import (
    staff_alert_message_text,
)
from app.modules.notifications.domain.interfaces.repositories import StaffAlertRepository
from app.modules.notifications.domain.rules.params import SUPPORTED_LANGUAGES
from app.modules.notifications.domain.rules.staff_alerts import NO_EMAIL_ACCOUNT_STATES

logger = logging.getLogger(__name__)

FALLBACK_LANGUAGE = "ru"


class SendStaffAlertEmailUseCase:
    """`notifications.send_staff_alert_email` (story 20-12; BRQ-13 A2, A17): e-mails one alert
    to its recipient, or to every staff account with one of its roles, in each staff member's
    language, with the address read from auth `StaffCredentialReader` at send time. A disabled
    account gets nothing. Runs in the job's transaction; the worker commits.

    `email_sent_at` is set once at least one message was accepted; when every message failed
    with `DependencyUnavailableError` the job raises and the worker retries the whole run. An
    address is never logged."""

    def __init__(
        self,
        staff_alerts: StaffAlertRepository,
        accounts: AccountReader,
        staff_credentials: StaffCredentialReader,
        email: EmailProvider,
        clock: Clock,
    ) -> None:
        self._staff_alerts = staff_alerts
        self._accounts = accounts
        self._staff_credentials = staff_credentials
        self._email = email
        self._clock = clock

    async def execute(self, alert_id: UUID) -> int:
        """The number of e-mails accepted by the provider."""
        alert = await self._staff_alerts.lock(alert_id)
        if alert is None or alert.email_sent_at is not None:
            return 0
        if alert.recipient_user_id is not None:
            recipient_ids = [alert.recipient_user_id]
        else:
            recipient_ids = list(await self._accounts.list_staff_user_ids(alert.roles))
        states = (
            await self._staff_credentials.get_staff_accounts(recipient_ids) if recipient_ids else {}
        )
        addressed = [
            (user_id, state.email)
            for user_id in recipient_ids
            if (state := states.get(user_id)) is not None
            and state.email
            and state.account_state not in NO_EMAIL_ACCOUNT_STATES
        ]
        if not addressed:
            logger.info("staff_alert_email_no_recipient alert_id=%s", alert_id)
            return 0
        languages = await self._accounts.get_languages([user_id for user_id, _ in addressed])
        recipient_languages = {
            user_id: language if language in SUPPORTED_LANGUAGES else FALLBACK_LANGUAGE
            for user_id, _ in addressed
            for language in [languages.get(user_id, FALLBACK_LANGUAGE)]
        }
        try:
            # Every text is rendered before the first message, so an alert is never half sent.
            texts = {
                language: staff_alert_message_text(alert.alert_type, alert.params, language)
                for language in set(recipient_languages.values())
            }
        except NotificationTextError:
            logger.exception(
                "staff_alert_email_text_failed alert_id=%s alert_type=%s",
                alert_id,
                alert.alert_type,
            )
            return 0
        sent = failed = 0
        for user_id, address in addressed:
            text = texts[recipient_languages[user_id]]
            try:
                await self._email.send(
                    EmailMessage(to_address=address, subject=text.title, body=text.message)
                )
            except DependencyUnavailableError:
                logger.warning("staff_alert_email_failed alert_id=%s user_id=%s", alert_id, user_id)
                failed += 1
            else:
                sent += 1
        if sent == 0:
            raise DependencyUnavailableError("email")
        await self._staff_alerts.mark_email_sent(alert_id, now=self._clock())
        logger.info("staff_alert_email_sent alert_id=%s sent=%s failed=%s", alert_id, sent, failed)
        return sent
