from app.modules.blocks.application.dto import UserMergedDto
from app.modules.blocks.domain.interfaces.repositories import BlockRepository


class MoveMergedBlocksUseCase:
    """Reaction to `users.user.merged` v1 (blocks.md §6.2; Decision Q-AUTH-1, B3, B4).

    Moves the provisional account's blocks, as blocker and as blocked, to the merged account.
    A row that would duplicate an existing pair or become a self-block is dropped. No event: the
    blocked users' visibility does not change beyond the new blocker id. Reads no clock.
    """

    def __init__(self, blocks: BlockRepository) -> None:
        self._blocks = blocks

    async def execute(self, merge: UserMergedDto) -> int:
        return await self._blocks.move_user_blocks(merge.user_id, merge.merged_into_user_id)
