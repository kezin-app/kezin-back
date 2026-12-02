"""Events blocks emits through the platform outbox (`_events.md`); registered in app/core.

Only the declarations live here; the stories that emit add the builders. A block or unblock is
never revealed to the blocked user, so no notification consumes these events.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

BLOCK_CREATED: Final = "blocks.block.created"
BLOCK_CREATED_VERSION: Final = 1
BLOCK_REMOVED: Final = "blocks.block.removed"
BLOCK_REMOVED_VERSION: Final = 1

BLOCKS_EVENTS: Final = (
    EventDefinition(BLOCK_CREATED, BLOCK_CREATED_VERSION),
    EventDefinition(BLOCK_REMOVED, BLOCK_REMOVED_VERSION),
)
