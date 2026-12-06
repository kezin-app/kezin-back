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


class CreateAccountNoticeUseCase:
    """N13 "signed out elsewhere" / "deletion confirmed" and N14 "ready" / "expired" from an
    auth or users event (story 20-7; BRQ-10 4.2, AC12). The creation pipeline drops erased and
    inactive users (the erasure tombstone, AD-4). Runs on the delivery's session; the worker
    commits."""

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
