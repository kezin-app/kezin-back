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


class ApplySessionRevocationUseCase:
    """`auth.session.revoked` (story 20-7; BRQ-10 4.7; `notifications.md` §6.2): deletes the
    push token bound to the revoked session for every reason, then, for `revoked_by_user`,
    creates N13 "signed out elsewhere". The token goes first in the same transaction, so the
    signed-out device never gets that push (D-NTF-7-4). The staff web-push token is story 20-14."""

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

    async def execute(self, session_id: UUID, notice: NotificationDraft | None) -> bool:
        """True when a token was deleted."""
        deleted = await self._tokens.delete_for_session(session_id)
        if notice is not None:
            await create_notification(
                notice,
                notifications=self._notifications,
                settings=self._settings,
                accounts=self._accounts,
                blocks=self._blocks,
                outbox=self._outbox,
                clock=self._clock,
            )
        return deleted
