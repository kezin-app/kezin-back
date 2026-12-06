from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.contracts.blocks import BlockReader
from app.common.events.outbox import EventOutbox
from app.common.integrations.email import EmailMessage, EmailProvider
from app.common.localization.service import DEFAULT_LOCALE
from app.modules.notifications.application.dto import GuestCaseEmail, NotificationDraft
from app.modules.notifications.application.operations.create_notification_operation import (
    create_notification,
)
from app.modules.notifications.application.texts.notification_message_text import (
    notification_message_text,
)
from app.modules.notifications.domain.enums import NotificationType
from app.modules.notifications.domain.interfaces.repositories import (
    NotificationRepository,
    SettingRepository,
)
from app.modules.notifications.domain.rules.params import CASE_NUMBER


class NotifyCaseStatusUseCase:
    """N10 for a status change (story 20-10; BRQ-10 R1, R7, AC11; BRQ-11 A1): a center item for
    the reporter and the notified subject, and an e-mail for a guest complaint, which has no
    account. The e-mail carries the case number and the status wording of N10 in the default
    language (a guest has no stored language) and never the reply text, which the event does not
    hold. A provider failure raises `DependencyUnavailableError`: the delivery rolls back and is
    retried, so a guest is never left without the e-mail. Runs on the delivery's session; the
    worker commits."""

    def __init__(
        self,
        notifications: NotificationRepository,
        settings: SettingRepository,
        accounts: AccountReader,
        blocks: BlockReader,
        outbox: EventOutbox,
        email: EmailProvider,
        clock: Clock,
    ) -> None:
        self._notifications = notifications
        self._settings = settings
        self._accounts = accounts
        self._blocks = blocks
        self._outbox = outbox
        self._email = email
        self._clock = clock

    async def execute(self, draft: NotificationDraft | None, guest: GuestCaseEmail | None) -> int:
        """The number of e-mails the provider accepted (0 or 1)."""
        if draft is not None:
            await create_notification(
                draft,
                notifications=self._notifications,
                settings=self._settings,
                accounts=self._accounts,
                blocks=self._blocks,
                outbox=self._outbox,
                clock=self._clock,
            )
        if guest is None:
            return 0
        text = notification_message_text(
            NotificationType.CASE_UPDATE,
            guest.variant,
            {CASE_NUMBER: guest.case_number},
            DEFAULT_LOCALE,
        )
        await self._email.send(
            EmailMessage(to_address=guest.address, subject=text.title, body=text.message)
        )
        return 1
