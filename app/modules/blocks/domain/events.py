"""Events blocks emits through the platform outbox (`_events.md`); registered in app/core.

Only the declarations live here; the stories that emit add the builders. A block or unblock is
never revealed to the blocked user, so no notification consumes these events.
"""

from datetime import datetime
from typing import Final

from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.blocks.domain.entities import Block

BLOCK_CREATED: Final = "blocks.block.created"
BLOCK_CREATED_VERSION: Final = 1
BLOCK_REMOVED: Final = "blocks.block.removed"
BLOCK_REMOVED_VERSION: Final = 1

REASON_UNBLOCKED: Final = "unblocked"
REASON_ACCOUNT_DELETED: Final = "account_deleted"

BLOCKS_EVENTS: Final = (
    EventDefinition(BLOCK_CREATED, BLOCK_CREATED_VERSION),
    EventDefinition(BLOCK_REMOVED, BLOCK_REMOVED_VERSION),
)


def block_created_event(block: Block) -> DomainEvent:
    """`blocks.block.created` v1: a user blocked another (blocks.md §6.1).

    Consumed by participations, chats and invitations; never by notifications (BRQ-11 R6).
    """
    return DomainEvent(
        name=BLOCK_CREATED,
        aggregate_id=block.id,
        payload={
            "blocker_id": block.blocker_id,
            "blocked_id": block.blocked_id,
            "created_at": block.created_at,
        },
        version=BLOCK_CREATED_VERSION,
    )


def block_removed_event(block: Block, *, removed_at: datetime, reason: str) -> DomainEvent:
    """`blocks.block.removed` v1: the block ended by `unblocked` or `account_deleted`
    (blocks.md §6.1). Consumed by chats. Removals from events made by the block are not undone."""
    return DomainEvent(
        name=BLOCK_REMOVED,
        aggregate_id=block.id,
        payload={
            "blocker_id": block.blocker_id,
            "blocked_id": block.blocked_id,
            "removed_at": removed_at,
            "reason": reason,
        },
        version=BLOCK_REMOVED_VERSION,
    )
