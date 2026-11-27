import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.sessions import SessionService
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.outbox import EventOutbox
from app.modules.users.application.dto import AccountDeletionDto, RequestAccountDeletionCommand
from app.modules.users.application.operations.apply_account_hold_operation import (
    apply_account_hold,
)
from app.modules.users.domain.entities import (
    DeletionRequested,
    NewAccountDeletion,
    NewAccountHold,
    NewConsentRecord,
)
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    ConsentMethod,
    ConsentType,
    DeletionEventReason,
    DeletionReason,
    DeletionSource,
    StatusChangeCause,
    UserStatus,
)
from app.modules.users.domain.events import consent_changed_event, user_deletion_requested_event
from app.modules.users.domain.exceptions import (
    AccountDeletionHoldNotAppliedError,
    AppAccountMissingError,
    DeletionAlreadyRequestedError,
)
from app.modules.users.domain.interfaces.repositories import (
    AccountDeletionRepository,
    AccountHoldRepository,
    ConsentRepository,
    UnitOfWork,
)
from app.modules.users.domain.rules.age import almaty_date
from app.modules.users.domain.rules.deletion_preview import ERASURE_WORKING_DAYS

logger = logging.getLogger(__name__)

# users.md §2.1a writers: a user deletion adds the hold with source `user`, a C1 withdrawal
# with source `c1_withdrawal`. No other reason reaches this use case.
_HOLD_SOURCE = {
    DeletionReason.USER_REQUEST: AccountHoldSource.USER,
    DeletionReason.CONSENT_WITHDRAWN: AccountHoldSource.C1_WITHDRAWAL,
}
_ALREADY_REQUESTED = (UserStatus.DELETION_REQUESTED, UserStatus.DELETED)


class RequestAccountDeletionUseCase:
    """`users_request_account_deletion` (users.yaml; BRQ-02 S5.1-S5.2, A2, A7, R7, AC8; BRQ-01
    4.6; BR-141; D-E2-R1; Q-USERS-5, Q-USERS-9).

    The due date (15 working days ahead, as an Asia/Almaty date) is computed before the lock.
    Then one transaction: locks the users row and refuses an account that is already
    `deletion_requested` or `deleted` (409 `DELETION_ALREADY_REQUESTED`); inserts the
    `user_deletions` row in `sign_in_blocked` (an open request that already exists is the same
    409); writes `deletion_requested_at` / `deletion_due_on`; for `consent_withdrawn` appends
    the C1 record `granted = false`, method `deletion`, and emits `users.consent.changed`; emits
    `users.user.deletion_requested` (reason `user`); and last adds the `deletion` hold (source
    `user`, or `c1_withdrawal`), which derives `deletion_requested`, emits
    `users.user.status_changed` and revokes every session; commits. The hold is last because
    the revocation also writes Redis tombstones a rollback cannot take back: only the commit
    can fail after it. A suspension, a ban or an open case never refuses the request, and
    nothing undoes it. Any failure rolls everything back; the Redis authorization version is
    written only after the commit. Allowed in a restricted session.
    """

    def __init__(
        self,
        holds: AccountHoldRepository,
        deletions: AccountDeletionRepository,
        consents: ConsentRepository,
        working_days: WorkingDayCalendarReader,
        outbox: EventOutbox,
        sessions: SessionService,
        access_state: AccessStateStore,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._holds = holds
        self._deletions = deletions
        self._consents = consents
        self._working_days = working_days
        self._outbox = outbox
        self._sessions = sessions
        self._access_state = access_state
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, user_id: UUID, command: RequestAccountDeletionCommand
    ) -> AccountDeletionDto:
        hold_source = _HOLD_SOURCE.get(command.reason)
        if hold_source is None:
            raise ValueError(f"a user cannot request a deletion with reason {command.reason}")
        due_on = almaty_date(
            await self._working_days.add_working_days(self._clock(), ERASURE_WORKING_DAYS)
        )
        try:
            account = (await self._holds.lock_accounts([user_id])).get(user_id)
            now = self._clock()
            if account is None:
                raise AppAccountMissingError()
            if account.derived.status in _ALREADY_REQUESTED:
                raise DeletionAlreadyRequestedError()
            deletion = await self._deletions.insert_deletion(
                user_id,
                NewAccountDeletion(
                    source=DeletionSource.USER,
                    reason=command.reason,
                    requested_at=now,
                    due_on=due_on,
                ),
            )
            if deletion is None:
                raise DeletionAlreadyRequestedError()
            await self._deletions.set_deletion_dates(
                user_id, requested_at=now, due_on=due_on, now=now
            )
            if command.reason is DeletionReason.CONSENT_WITHDRAWN:
                record = await self._consents.insert_consent_record(
                    user_id,
                    NewConsentRecord(
                        consent_type=ConsentType.C1,
                        granted=False,
                        documents=(),
                        method=ConsentMethod.DELETION,
                    ),
                    now,
                )
                await self._outbox.emit(consent_changed_event(record))
            await self._outbox.emit(
                user_deletion_requested_event(
                    DeletionRequested(
                        user_id=user_id,
                        requested_at=now,
                        scheduled_for=due_on,
                        reason=DeletionEventReason.USER,
                    )
                )
            )
            # Last: it revokes the sessions, and their Redis tombstones outlive a rollback.
            change = await apply_account_hold(
                self._holds,
                self._outbox,
                self._sessions,
                self._access_state,
                self._session,
                user_id=user_id,
                add=NewAccountHold(
                    kind=AccountHoldKind.DELETION,
                    source=hold_source,
                    source_ref=deletion.id,
                    starts_at=now,
                ),
                cause=StatusChangeCause.DELETION_REQUESTED,
                now=now,
            )
            if change is None or change.derived.status is not UserStatus.DELETION_REQUESTED:
                # Without the status change no session was revoked: never commit that.
                logger.error("account_deletion_hold_not_applied user_id=%s", user_id)
                raise AccountDeletionHoldNotAppliedError()
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        return AccountDeletionDto(
            status=UserStatus.DELETION_REQUESTED, requested_at=now, deletion_due_on=due_on
        )
