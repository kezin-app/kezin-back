import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.sessions import SessionService
from app.common.events.outbox import EventOutbox
from app.modules.users.application.dto import HoldReleaseResult, ModerationHoldEnd
from app.modules.users.application.operations.apply_account_hold_operation import (
    apply_account_hold,
)
from app.modules.users.application.operations.lock_live_account_operation import lock_live_account
from app.modules.users.domain.entities import HoldRelease
from app.modules.users.domain.enums import HoldReleaseCause, StatusChangeCause
from app.modules.users.domain.interfaces.repositories import AccountHoldRepository
from app.modules.users.domain.rules.account_status import RELEASABLE_HOLD_KINDS
from app.modules.users.domain.rules.moderation_holds import ACCOUNT_TARGET_TYPE

logger = logging.getLogger(__name__)

_NOTHING = HoldReleaseResult(released=False, status_changed=False)

_STATUS_CAUSE = {
    HoldReleaseCause.MODERATION_REVERTED: StatusChangeCause.MODERATION_REVERTED,
    HoldReleaseCause.MODERATION_ENDED: StatusChangeCause.MODERATION_ENDED,
}


class ReleaseModerationHoldUseCase:
    """`reports.moderation_action.reverted` / `ended` → release one hold (users.md §2.1a, §6.2;
    BRQ-13 A10; AD-10; subscribers `users.release_reverted_hold`, `users.release_ended_hold`).

    Releases only the unreleased `suspension` or `ban` hold of the target account whose
    `source_ref` is the given action id, with the cause of the event; a release that matches
    nothing, a target that is not an account, and an unknown or erased account change nothing.
    The status is recomputed from the holds that remain, so a deletion hold still wins and
    nothing "restores the previous status". Runs on the delivery's session and never commits.
    """

    def __init__(
        self,
        holds: AccountHoldRepository,
        accounts: AccountReader,
        outbox: EventOutbox,
        sessions: SessionService,
        access_state: AccessStateStore,
        session: AsyncSession,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._holds = holds
        self._accounts = accounts
        self._outbox = outbox
        self._sessions = sessions
        self._access_state = access_state
        self._session = session
        self._clock = clock

    async def execute(self, end: ModerationHoldEnd, cause: HoldReleaseCause) -> HoldReleaseResult:
        """Returns whether a hold was released and whether the status changed."""
        if end.target_type != ACCOUNT_TARGET_TYPE:
            return _NOTHING
        if await lock_live_account(self._holds, self._accounts, end.target_id) is None:
            logger.info(
                "users_moderation_dropped user_id=%s reason=unknown_or_erased", end.target_id
            )
            return _NOTHING
        now = self._clock()
        released = any(
            hold.source_ref == end.source_ref and hold.kind in RELEASABLE_HOLD_KINDS
            for hold in await self._holds.list_active_holds(end.target_id, now)
        )
        change = await apply_account_hold(
            self._holds,
            self._outbox,
            self._sessions,
            self._access_state,
            self._session,
            user_id=end.target_id,
            release=HoldRelease(source_ref=end.source_ref, release_cause=cause),
            cause=_STATUS_CAUSE[cause],
            now=now,
        )
        return HoldReleaseResult(released=released, status_changed=change is not None)
