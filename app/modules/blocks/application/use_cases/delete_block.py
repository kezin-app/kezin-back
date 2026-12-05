from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.blocks.domain.events import REASON_UNBLOCKED, block_removed_event
from app.modules.blocks.domain.exceptions import BlockNotFoundError
from app.modules.blocks.domain.interfaces.repositories import BlockRepository, UnitOfWork


class DeleteBlockUseCase:
    """`blocks_delete_block` (blocks.yaml; BRQ-11 S3 step 2, R6; BRQ-09 S3 step 2, R4).

    Deletes the caller's block of `blocked_user_id` (also the 5-second Undo), writes
    `blocks.block.removed` (reason `unblocked`) in the same transaction and commits. No such block
    is `BLOCK_NOT_FOUND`. The other user is not told, and removals from events made by the block
    are not undone. The clock is read once.
    """

    def __init__(
        self,
        blocks: BlockRepository,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._blocks = blocks
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, blocker_id: UUID, blocked_user_id: UUID) -> None:
        removed_at = self._clock()
        block = await self._blocks.delete(blocker_id, blocked_user_id)
        if block is None:
            raise BlockNotFoundError()
        await self._outbox.emit(
            block_removed_event(block, removed_at=removed_at, reason=REASON_UNBLOCKED)
        )
        await self._unit_of_work.commit()
