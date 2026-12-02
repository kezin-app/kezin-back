"""Event subscribers blocks declares (blocks.md §6.2). The composition root builds them with
their repositories and lists them in `build_subscribers()`."""

import logging
from collections.abc import Callable
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.blocks.application.mappers.user_event_mapper import (
    parse_user_deleted,
    parse_user_merged,
)
from app.modules.blocks.application.use_cases.move_merged_blocks import MoveMergedBlocksUseCase
from app.modules.blocks.application.use_cases.remove_user_blocks import RemoveUserBlocksUseCase
from app.modules.blocks.domain.interfaces.repositories import BlockRepository

logger = logging.getLogger(__name__)

REMOVE_USER_BLOCKS_SUBSCRIBER: Final = "blocks.remove_user_blocks"
MOVE_MERGED_BLOCKS_SUBSCRIBER: Final = "blocks.move_merged_blocks"
USER_DELETED_EVENT: Final = "users.user.deleted"
USER_DELETED_EVENT_VERSION: Final = 2
USER_MERGED_EVENT: Final = "users.user.merged"
USER_MERGED_EVENT_VERSION: Final = 1


class _RemoveUserBlocksSubscriber(Subscriber):
    """`users.user.deleted` → delete the user's blocks both ways (BRQ-11 4.7)."""

    name = REMOVE_USER_BLOCKS_SUBSCRIBER
    event_name = USER_DELETED_EVENT
    event_version = USER_DELETED_EVENT_VERSION

    def __init__(
        self,
        blocks_for: Callable[[AsyncSession], BlockRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._blocks_for = blocks_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        deletion = parse_user_deleted(event.payload, aggregate_id=event.aggregate_id)
        removed = await RemoveUserBlocksUseCase(
            self._blocks_for(session), self._outbox_for(session)
        ).execute(deletion)
        logger.info(
            "blocks_user_blocks_removed user_id=%s outbox_id=%s removed=%s",
            deletion.user_id,
            event.outbox_id,
            removed,
        )


class _MoveMergedBlocksSubscriber(Subscriber):
    """`users.user.merged` → move the provisional account's blocks (Decision Q-AUTH-1)."""

    name = MOVE_MERGED_BLOCKS_SUBSCRIBER
    event_name = USER_MERGED_EVENT
    event_version = USER_MERGED_EVENT_VERSION

    def __init__(self, blocks_for: Callable[[AsyncSession], BlockRepository]) -> None:
        self._blocks_for = blocks_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        merge = parse_user_merged(event.payload, aggregate_id=event.aggregate_id)
        moved = await MoveMergedBlocksUseCase(self._blocks_for(session)).execute(merge)
        logger.info(
            "blocks_merged_blocks_moved user_id=%s merged_into_user_id=%s outbox_id=%s moved=%s",
            merge.user_id,
            merge.merged_into_user_id,
            event.outbox_id,
            moved,
        )


def remove_user_blocks_subscriber(
    blocks_for: Callable[[AsyncSession], BlockRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _RemoveUserBlocksSubscriber(blocks_for, outbox_for)


def move_merged_blocks_subscriber(
    blocks_for: Callable[[AsyncSession], BlockRepository],
) -> Subscriber:
    return _MoveMergedBlocksSubscriber(blocks_for)
