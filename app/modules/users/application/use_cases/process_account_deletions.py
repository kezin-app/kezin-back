import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, datetime, time
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import StaffRole
from app.common.contracts.open_matters import OpenMattersReader
from app.common.contracts.sessions import SessionService
from app.common.contracts.staff_alerts import StaffAlertService
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.outbox import EventOutbox
from app.modules.users.application.operations.apply_account_hold_operation import (
    recompute_account_status,
)
from app.modules.users.domain.entities import AccountDeletion, AccountDeletionsRun, AccountErasure
from app.modules.users.domain.enums import (
    DataExportStatus,
    DeletionStatus,
    StatusChangeCause,
    UserStatus,
)
from app.modules.users.domain.events import export_expired_event, user_deleted_event
from app.modules.users.domain.exceptions import (
    AccountErasureNotAppliedError,
    AppAccountMissingError,
)
from app.modules.users.domain.interfaces.integrations import DataExportStorage
from app.modules.users.domain.interfaces.repositories import (
    AccountDeletionRepository,
    AccountHoldRepository,
    DataExportRepository,
    UnitOfWork,
)
from app.modules.users.domain.rules.age import ALMATY, almaty_date
from app.modules.users.domain.rules.erasure import (
    DUE_SOON_WORKING_DAYS,
    build_held_scopes,
    erasure_status,
    is_due_soon,
)

logger = logging.getLogger(__name__)

ERASURE_BATCH_SIZE: Final = 100
_DUE_SOON_ALERT_ROLES: Final[tuple[StaffRole, ...]] = ("admin", "super_admin")
# The alert names the last moment of the due day in Almaty: notifications renders `due_at` as a
# date and time in the staff member's locale (`deletion_due_soon` params, story 20-12).
_DUE_DAY_END: Final = time(23, 59)


def _due_at(due_on: date) -> datetime:
    return datetime.combine(due_on, _DUE_DAY_END, tzinfo=ALMATY)


class ProcessAccountDeletionsUseCase:
    """`users.process_account_deletions` (users.md §2.1 "Erasure", §2.6, §2.7, §7; BRQ-02 S5.3,
    A8, A9, AC9; BR-141; Q-USERS-5, Q-USERS-6; D-E3-7, D-E3-8, D-E3-9).

    The job's own session only lists the `sign_in_blocked` requests, in batches, oldest
    `due_on` first, and its transaction ends before a batch is processed. A request within 2
    working days of `due_on` (or past it) is logged at WARNING as `account_deletion_due_soon`.

    Every request is then erased in a session and transaction of its own. It locks the request
    row (`SKIP LOCKED`) and does nothing unless the request is still `sign_in_blocked`. It
    builds `held_scopes` from the active legal holds and the open matters (never module
    `auth`) under the lock of the users row, sets `deleted_at`, recomputes the status to `deleted` (cause `deletion_requested`:
    the erasure completes that request, and the contract has no erasure cause), which bumps the
    authorization version and emits `users.user.status_changed`, clears the personal fields,
    deletes the user's stored idempotency responses, sets every `preparing` or `ready` data export
    of the user `expired` with `object_key` cleared, deletes its file from the store (a missing
    file is not an error; a store failure fails the request, which stays `sign_in_blocked`) and
    emits `users.export.expired` for each export that was `ready`, emits `users.user.deleted` v2
    and ends the request as `completed`, or as `partially_held` with its `held_scopes`. The commit goes
    through the unit of work, so the Redis authorization version is written only after it.

    The status is written before the fields are cleared, because `ck_users_app_profile` allows
    an app user without a display name only once the status is `deleted`. A failing request is
    rolled back, logged at ERROR and left `sign_in_blocked` for the next run; the others are
    still processed. Consent records, acknowledgments and the request row remain. A finished
    request is never read again, so `users.user.deleted` is emitted once per user. A request of
    an account that is already `deleted` (or has `deleted_at`) is closed as `completed` with no
    other write and no event; a recompute that does not report `deleted` is a defect and rolls
    the erasure back. The run summary is logged at WARNING when a request failed.
    """

    def __init__(
        self,
        deletions: AccountDeletionRepository,
        listing: UnitOfWork,
        new_session: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        *,
        holds_for: Callable[[AsyncSession], AccountHoldRepository],
        deletions_for: Callable[[AsyncSession], AccountDeletionRepository],
        exports_for: Callable[[AsyncSession], DataExportRepository],
        storage: DataExportStorage,
        outbox_for: Callable[[AsyncSession], EventOutbox],
        unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
        delete_idempotency_keys: Callable[[AsyncSession, UUID], Awaitable[int]],
        open_matters: OpenMattersReader,
        working_days: WorkingDayCalendarReader,
        sessions: SessionService,
        access_state: AccessStateStore,
        alerts: StaffAlertService | None = None,
        clock: Clock = utc_now,
        batch_size: int = ERASURE_BATCH_SIZE,
    ) -> None:
        self._deletions = deletions
        self._listing = listing
        self._new_session = new_session
        self._holds_for = holds_for
        self._deletions_for = deletions_for
        self._exports_for = exports_for
        self._storage = storage
        self._outbox_for = outbox_for
        self._unit_of_work_for = unit_of_work_for
        self._delete_idempotency_keys = delete_idempotency_keys
        self._open_matters = open_matters
        self._working_days = working_days
        self._sessions = sessions
        self._access_state = access_state
        self._alerts = alerts
        self._clock = clock
        self._batch_size = batch_size

    async def execute(self) -> AccountDeletionsRun:
        due_soon_until = almaty_date(
            await self._working_days.add_working_days(self._clock(), DUE_SOON_WORKING_DAYS)
        )
        erased = partially_held = skipped = failed = due_soon = 0
        last: AccountDeletion | None = None
        while True:
            batch = await self._deletions.list_sign_in_blocked(limit=self._batch_size, after=last)
            # The listing transaction ends here: a request is erased on a connection of its own.
            await self._listing.rollback()
            for deletion in batch:
                due_soon += await self._report_if_due_soon(deletion, due_soon_until)
                try:
                    erasure = await self._erase(deletion.id)
                except Exception as error:
                    failed += 1
                    logger.error(
                        "account_erasure_failed user_id=%s deletion_id=%s error=%s",
                        deletion.user_id,
                        deletion.id,
                        type(error).__name__,
                        exc_info=True,
                    )
                    continue
                if erasure is None:
                    skipped += 1
                elif erasure.status is DeletionStatus.PARTIALLY_HELD:
                    partially_held += 1
                else:
                    erased += 1
            if len(batch) < self._batch_size:
                break
            last = batch[-1]
        outcome = AccountDeletionsRun(
            erased=erased,
            partially_held=partially_held,
            skipped=skipped,
            failed=failed,
            due_soon=due_soon,
        )
        logger.log(
            logging.WARNING if failed else logging.INFO,
            "users_account_deletions_processed erased=%s partially_held=%s skipped=%s "
            "failed=%s due_soon=%s",
            erased,
            partially_held,
            skipped,
            failed,
            due_soon,
        )
        return outcome

    async def _report_if_due_soon(self, deletion: AccountDeletion, due_soon_until: date) -> int:
        if not is_due_soon(deletion.due_on, due_soon_until):
            return 0
        logger.warning(
            "account_deletion_due_soon user_id=%s due_on=%s", deletion.user_id, deletion.due_on
        )
        await self._send_due_soon_alert(deletion)
        return 1

    async def _send_due_soon_alert(self, deletion: AccountDeletion) -> None:
        """The staff alert of a request close to its deadline (BRQ-13 R8; users.md §7). It goes
        out in a session of its own, so the run's listing transaction does not undo it, and a
        failing alert never stops the erasure."""
        if self._alerts is None:
            return
        try:
            async with self._new_session() as session:
                unit_of_work = self._unit_of_work_for(session)
                try:
                    await self._alerts.send(
                        session,
                        "deletion_due_soon",
                        _DUE_SOON_ALERT_ROLES,
                        "deletion",
                        deletion.id,
                        {"due_at": _due_at(deletion.due_on).isoformat()},
                    )
                    await unit_of_work.commit()
                except BaseException:
                    await unit_of_work.rollback()
                    raise
        except Exception as error:
            logger.error(
                "account_deletion_alert_failed deletion_id=%s error=%s",
                deletion.id,
                type(error).__name__,
            )

    async def _erase(self, deletion_id: UUID) -> AccountErasure | None:
        async with self._new_session() as session:
            unit_of_work = self._unit_of_work_for(session)
            try:
                erasure = await self._erase_in(session, deletion_id)
                await unit_of_work.commit()
            except BaseException:
                await unit_of_work.rollback()
                raise
        if erasure is not None:
            logger.info(
                "account_erased user_id=%s deletion_id=%s status=%s held_scopes=%s",
                erasure.user_id,
                deletion_id,
                erasure.status.value,
                len(erasure.held_scopes),
            )
        return erasure

    async def _expire_exports(
        self, session: AsyncSession, outbox: EventOutbox, user_id: UUID, now: datetime
    ) -> None:
        exports = self._exports_for(session)
        for export in await exports.lock_open_for_user(user_id):
            if export.object_key is not None:
                await self._storage.delete_object(export.object_key)
            await exports.mark_expired(export.id)
            if export.status is DataExportStatus.READY:
                await outbox.emit(export_expired_event(export, at=now))

    async def _erase_in(self, session: AsyncSession, deletion_id: UUID) -> AccountErasure | None:
        deletions = self._deletions_for(session)
        deletion = await deletions.lock_sign_in_blocked(deletion_id)
        if deletion is None:
            return None
        user_id = deletion.user_id
        holds = self._holds_for(session)
        # The users row is locked before the holds are read, so none is placed in between.
        account = (await holds.lock_accounts([user_id])).get(user_id)
        if account is None:
            raise AppAccountMissingError()
        now = self._clock()
        if account.deleted_at is not None or account.derived.status is UserStatus.DELETED:
            # Already erased or merged: close the request and leave the account as it is.
            await deletions.finish_deletion(
                deletion_id, status=DeletionStatus.COMPLETED, held_scopes=(), completed_at=now
            )
            logger.info(
                "account_deletion_closed_already_deleted user_id=%s deletion_id=%s",
                user_id,
                deletion_id,
            )
            return None
        outbox = self._outbox_for(session)
        held_scopes = build_held_scopes(
            await deletions.list_active_legal_holds(user_id),
            await self._open_matters.get_open_matters(user_id),
        )
        await deletions.set_deleted_at(user_id, now)
        change = await recompute_account_status(
            holds,
            outbox,
            self._sessions,
            self._access_state,
            session,
            user_id=user_id,
            cause=StatusChangeCause.DELETION_REQUESTED,
            now=now,
        )
        if change is None or change.derived.status is not UserStatus.DELETED:
            raise AccountErasureNotAppliedError()
        await deletions.clear_personal_fields(user_id, now)
        await self._delete_idempotency_keys(session, user_id)
        await self._expire_exports(session, outbox, user_id, now)
        await outbox.emit(
            user_deleted_event(user_id=user_id, deleted_at=now, held_scopes=held_scopes)
        )
        status = erasure_status(held_scopes)
        await deletions.finish_deletion(
            deletion_id,
            status=status,
            held_scopes=held_scopes,
            completed_at=now if status is DeletionStatus.COMPLETED else None,
        )
        return AccountErasure(
            user_id=user_id, deleted_at=now, status=status, held_scopes=held_scopes
        )
