from uuid import UUID

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.contracts.blocks import BlockReader
from app.common.events.outbox import EventOutbox
from app.modules.notifications.application.dto import NotificationDraft
from app.modules.notifications.application.operations.create_notification_operation import (
    create_notification,
)
from app.modules.notifications.domain.interfaces.repositories import (
    NotificationRepository,
    SettingRepository,
)


class CreateReportNoticeUseCase:
    """N10 "received" and N11 from a reports event (story 20-10; BRQ-10 R1, R7, AC11, AC14). The
    creation pipeline drops erased users and accounts that may not get the item. Runs on the
    delivery's session; the worker commits."""

    def __init__(
        self,
        notifications: NotificationRepository,
        settings: SettingRepository,
        accounts: AccountReader,
        blocks: BlockReader,
        outbox: EventOutbox,
        clock: Clock,
    ) -> None:
        self._notifications = notifications
        self._settings = settings
        self._accounts = accounts
        self._blocks = blocks
        self._outbox = outbox
        self._clock = clock

    async def execute(self, draft: NotificationDraft | None) -> list[UUID]:
        """The created notification ids; none for an event that notifies nobody."""
        if draft is None:
            return []
        return await create_notification(
            draft,
            notifications=self._notifications,
            settings=self._settings,
            accounts=self._accounts,
            blocks=self._blocks,
            outbox=self._outbox,
            clock=self._clock,
        )
