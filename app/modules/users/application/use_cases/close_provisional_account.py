import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.account_merge import AccountMergeNotAllowed
from app.common.contracts.sessions import SessionService
from app.common.events.outbox import EventOutbox
from app.modules.users.application.operations.apply_account_hold_operation import (
    apply_account_hold,
)
from app.modules.users.domain.entities import NewAccountHold
from app.modules.users.domain.enums import AccountHoldKind, AccountHoldSource, StatusChangeCause
from app.modules.users.domain.events import user_merged_event
from app.modules.users.domain.interfaces.repositories import AccountHoldRepository
from app.modules.users.domain.rules.account_merge import may_close_provisional_account

logger = logging.getLogger(__name__)


class CloseProvisionalAccountUseCase:
    """`AccountMergeService.close_provisional_account` (`_ports.md`; BRQ-01 A12, AC8; AD-10).

    Runs in the caller's transaction and never commits. Locks both users rows in ascending id
    order, refuses with `AccountMergeNotAllowed` unless the provisional account is an `active`
    app user and the target exists and is not `deleted`, then adds the `merge` hold
    (`source_ref` = the merged-into id), which derives `deleted` and emits
    `users.user.status_changed` (cause `merge`), and emits `users.user.merged`. Sessions are not
    revoked here: auth revokes them with `account_linked`.
    """

    def __init__(
        self,
        holds: AccountHoldRepository,
        outbox: EventOutbox,
        sessions: SessionService,
        access_state: AccessStateStore,
        session: AsyncSession,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._holds = holds
        self._outbox = outbox
        self._sessions = sessions
        self._access_state = access_state
        self._session = session
        self._clock = clock

    async def execute(self, user_id: UUID, merged_into_user_id: UUID) -> None:
        if user_id == merged_into_user_id:
            raise AccountMergeNotAllowed()
        accounts = await self._holds.lock_accounts([user_id, merged_into_user_id])
        provisional = accounts.get(user_id)
        target = accounts.get(merged_into_user_id)
        if provisional is None or target is None:
            raise AccountMergeNotAllowed()
        if not may_close_provisional_account(provisional, target):
            raise AccountMergeNotAllowed()
        now = self._clock()
        change = await apply_account_hold(
            self._holds,
            self._outbox,
            self._sessions,
            self._access_state,
            self._session,
            user_id=user_id,
            add=NewAccountHold(
                kind=AccountHoldKind.MERGE,
                source=AccountHoldSource.MERGE,
                source_ref=merged_into_user_id,
                starts_at=now,
            ),
            cause=StatusChangeCause.MERGE,
            now=now,
        )
        if change is None:
            logger.warning(
                "account_merge_hold_not_added user_id=%s merged_into_user_id=%s",
                user_id,
                merged_into_user_id,
            )
            raise AccountMergeNotAllowed()
        await self._outbox.emit(
            user_merged_event(
                user_id=user_id, merged_into_user_id=merged_into_user_id, merged_at=now
            )
        )
