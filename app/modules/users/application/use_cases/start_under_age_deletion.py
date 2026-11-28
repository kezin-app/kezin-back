import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.sessions import SessionService
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.outbox import EventOutbox
from app.modules.users.application.dto import AgeCheckDecision
from app.modules.users.application.operations.apply_account_hold_operation import (
    apply_account_hold,
)
from app.modules.users.application.operations.lock_live_account_operation import lock_live_account
from app.modules.users.application.operations.open_account_deletion_operation import (
    open_account_deletion,
)
from app.modules.users.domain.entities import NewAccountHold
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    DeletionEventReason,
    DeletionReason,
    DeletionSource,
    StatusChangeCause,
    UserStatus,
)
from app.modules.users.domain.exceptions import (
    AccountDeletionHoldNotAppliedError,
    DeletionAlreadyRequestedError,
)
from app.modules.users.domain.interfaces.repositories import (
    AccountDeletionRepository,
    AccountHoldRepository,
    ConsentRepository,
)
from app.modules.users.domain.rules.age import almaty_date
from app.modules.users.domain.rules.deletion_hold import deletion_hold_took_effect
from app.modules.users.domain.rules.deletion_preview import ERASURE_WORKING_DAYS

logger = logging.getLogger(__name__)

_ALREADY_REQUESTED = (UserStatus.DELETION_REQUESTED, UserStatus.DELETED)


class StartUnderAgeDeletionUseCase:
    """`reports.age_check.expired` / `confirmed` → the `under_age` deletion (users.md §2.1a,
    §2.6, §6.2; BRQ-01 A15; BRQ-13 A7; SPEC Assumptions; subscribers
    `users.delete_on_age_check_expired`, `users.delete_on_age_check_confirmed`).

    The shared deletion steps run with source `staff` (the contract's source enum has no
    age-check value), reason `under_age`, an `age_check` hold (source `age_check`, `source_ref`
    = the deletion id, cause `age_check`), every session revoked, and
    `users.user.deletion_requested` with reason `under_age`. The latest C5 record, when granted, is withdrawn (method `deletion`). The 30-day identity
    flag is kept.
    An account that is already `deletion_requested` or `deleted`, one with an open deletion
    request, and an unknown or erased account are left unchanged. Runs on the delivery's session
    and never commits.
    """

    def __init__(
        self,
        holds: AccountHoldRepository,
        deletions: AccountDeletionRepository,
        consents: ConsentRepository,
        accounts: AccountReader,
        working_days: WorkingDayCalendarReader,
        outbox: EventOutbox,
        sessions: SessionService,
        access_state: AccessStateStore,
        session: AsyncSession,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._holds = holds
        self._deletions = deletions
        self._consents = consents
        self._accounts = accounts
        self._working_days = working_days
        self._outbox = outbox
        self._sessions = sessions
        self._access_state = access_state
        self._session = session
        self._clock = clock

    async def execute(self, decision: AgeCheckDecision) -> bool:
        """Returns whether a deletion was started."""
        user_id = decision.user_id
        account = await lock_live_account(self._holds, self._accounts, user_id)
        if account is None:
            logger.info("users_age_check_dropped user_id=%s reason=unknown_or_erased", user_id)
            return False
        if account.derived.status in _ALREADY_REQUESTED:
            return False
        now = self._clock()
        due_on = almaty_date(await self._working_days.add_working_days(now, ERASURE_WORKING_DAYS))
        try:
            deletion = await open_account_deletion(
                self._deletions,
                self._consents,
                self._outbox,
                user_id=user_id,
                source=DeletionSource.STAFF,
                reason=DeletionReason.UNDER_AGE,
                event_reason=DeletionEventReason.UNDER_AGE,
                due_on=due_on,
                now=now,
            )
        except DeletionAlreadyRequestedError:
            # An open request exists; the insert wrote nothing.
            return False
        # Last: it revokes the sessions, and their Redis tombstones outlive a rollback.
        change = await apply_account_hold(
            self._holds,
            self._outbox,
            self._sessions,
            self._access_state,
            self._session,
            user_id=user_id,
            add=NewAccountHold(
                kind=AccountHoldKind.AGE_CHECK,
                source=AccountHoldSource.AGE_CHECK,
                source_ref=deletion.id,
                starts_at=now,
            ),
            cause=StatusChangeCause.AGE_CHECK,
            now=now,
        )
        if not deletion_hold_took_effect(change):
            # The worker rolls the delivery back: no row and no inbox record stay.
            logger.error("age_check_hold_not_applied user_id=%s", user_id)
            raise AccountDeletionHoldNotAppliedError()
        return True
