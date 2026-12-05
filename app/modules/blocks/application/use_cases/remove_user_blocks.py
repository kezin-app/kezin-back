from app.common.events.outbox import EventOutbox
from app.modules.blocks.application.dto import UserDeletedDto
from app.modules.blocks.domain.events import REASON_ACCOUNT_DELETED, block_removed_event
from app.modules.blocks.domain.interfaces.repositories import BlockRepository


class RemoveUserBlocksUseCase:
    """Reaction to `users.user.deleted` v2 (blocks.md §6.2; BRQ-11 4.7).

    Deletes every block where the user is the blocker or the blocked and writes one
    `blocks.block.removed` (reason `account_deleted`, `removed_at` the event's `deleted_at`) per
    removed row, in the subscriber's transaction. The subscriber inbox makes a redelivery a no-op;
    a second event after the rows are gone removes nothing and emits nothing. Reads no clock.
    """

    def __init__(self, blocks: BlockRepository, outbox: EventOutbox) -> None:
        self._blocks = blocks
        self._outbox = outbox

    async def execute(self, deletion: UserDeletedDto) -> int:
        removed = await self._blocks.delete_all_of_user(deletion.user_id)
        for block in removed:
            await self._outbox.emit(
                block_removed_event(
                    block, removed_at=deletion.deleted_at, reason=REASON_ACCOUNT_DELETED
                )
            )
        return len(removed)
