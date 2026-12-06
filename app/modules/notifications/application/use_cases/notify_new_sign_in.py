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
    PushTokenRepository,
    SettingRepository,
)
from app.modules.notifications.domain.rules.account_notices import has_other_device


class NotifyNewSignInUseCase:
    """N13 "new sign-in" (story 20-7; BRQ-10 4.2; BRQ-01 S8; `_events.md` auth.session.created):
    created only when the user already has a device on another session (D-NTF-7-2), and pushed
    to those devices, never to the new session's (D-NTF-7-3). Erased and inactive users get
    nothing (creation pipeline)."""

    def __init__(
        self,
        tokens: PushTokenRepository,
        notifications: NotificationRepository,
        settings: SettingRepository,
        accounts: AccountReader,
        blocks: BlockReader,
        outbox: EventOutbox,
        clock: Clock,
    ) -> None:
        self._tokens = tokens
        self._notifications = notifications
        self._settings = settings
        self._accounts = accounts
        self._blocks = blocks
        self._outbox = outbox
        self._clock = clock

    async def execute(self, draft: NotificationDraft | None) -> list[UUID]:
        if draft is None or draft.excluded_session_id is None:
            return []
        [user_id] = draft.recipient_ids
        devices = await self._tokens.list_devices(user_id)
        if not has_other_device(
            (device.session_id for device in devices), draft.excluded_session_id
        ):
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
