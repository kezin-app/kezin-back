import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.open_matters import OpenMattersReader
from app.common.events.outbox import EventOutbox
from app.modules.users.domain.entities import AccountDeletion
from app.modules.users.domain.enums import DeletionStatus
from app.modules.users.domain.events import legal_hold_released_event
from app.modules.users.domain.interfaces.repositories import (
    AccountDeletionRepository,
    UnitOfWork,
)
from app.modules.users.domain.rules.erasure import erasure_status
from app.modules.users.domain.rules.legal_holds import split_held_scopes

logger = logging.getLogger(__name__)

RELEASE_BATCH_SIZE: Final = 100


class ReleaseHeldScopesUseCase:
    """`users.release_held_scopes` (users.md §7; BRQ-02 A8; adversary F9; admin foundation
    story 13-8).

    Run on a hold release and daily. The job's own session only lists the `partially_held`
    requests, in batches by id, and its transaction ends before a batch is processed. Every
    request is handled in a session and transaction of its own: it locks the request row
    (`SKIP LOCKED`), does nothing unless it is still `partially_held`, re-reads the user's active
    legal holds and open matters, and compares them with the stored `held_scopes` by `hold_id`.
    A stored scope that is no longer held is emitted once as `users.legal_hold.released` v1
    (module, object type and ids as stored) and leaves `held_scopes` in the same transaction, so
    a run that repeats emits nothing. A scope placed after the erasure is never added. With no
    scope left the request is `completed` with `completed_at`. A failing request is rolled back,
    logged at ERROR and left as it was; the others are still processed.
    """

    def __init__(
        self,
        deletions: AccountDeletionRepository,
        listing: UnitOfWork,
        new_session: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        *,
        deletions_for: Callable[[AsyncSession], AccountDeletionRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
        open_matters: OpenMattersReader,
        clock: Clock = utc_now,
        batch_size: int = RELEASE_BATCH_SIZE,
    ) -> None:
        self._deletions = deletions
        self._listing = listing
        self._new_session = new_session
        self._deletions_for = deletions_for
        self._outbox_for = outbox_for
        self._unit_of_work_for = unit_of_work_for
        self._open_matters = open_matters
        self._clock = clock
        self._batch_size = batch_size

    async def execute(self) -> int:
        """The number of scopes released in this run."""
        released = 0
        failed = 0
        last: AccountDeletion | None = None
        while True:
            batch = await self._deletions.list_partially_held(limit=self._batch_size, after=last)
            await self._listing.rollback()
            for deletion in batch:
                try:
                    released += await self._release(deletion.id)
                except Exception as error:
                    failed += 1
                    logger.error(
                        "held_scopes_release_failed user_id=%s deletion_id=%s error=%s",
                        deletion.user_id,
                        deletion.id,
                        type(error).__name__,
                        exc_info=True,
                    )
            if len(batch) < self._batch_size:
                break
            last = batch[-1]
        logger.log(
            logging.WARNING if failed else logging.INFO,
            "users_held_scopes_released released=%s failed=%s",
            released,
            failed,
        )
        return released

    async def _release(self, deletion_id: UUID) -> int:
        async with self._new_session() as session:
            unit_of_work = self._unit_of_work_for(session)
            try:
                released = await self._release_in(session, deletion_id)
                await unit_of_work.commit()
            except BaseException:
                await unit_of_work.rollback()
                raise
        return released

    async def _release_in(self, session: AsyncSession, deletion_id: UUID) -> int:
        deletions = self._deletions_for(session)
        deletion = await deletions.lock_partially_held(deletion_id)
        if deletion is None:
            return 0
        user_id = deletion.user_id
        still_held = {hold.id for hold in await deletions.list_active_legal_holds(user_id)} | {
            matter.case_id for matter in await self._open_matters.get_open_matters(user_id)
        }
        remaining, released = split_held_scopes(deletion.held_scopes, still_held)
        if not released:
            return 0
        now = self._clock()
        outbox = self._outbox_for(session)
        for scope in released:
            await outbox.emit(
                legal_hold_released_event(user_id=user_id, scope=scope, released_at=now)
            )
        status = erasure_status(remaining)
        await deletions.finish_deletion(
            deletion_id,
            status=status,
            held_scopes=remaining,
            completed_at=now if status is DeletionStatus.COMPLETED else None,
        )
        return len(released)
