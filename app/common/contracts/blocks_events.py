"""Events consumed from blocks. Owner: blocks. Consumer: invitations.

The blocks module is not on main yet, so the one event invitations subscribes to (`_events.md`) is
declared here as a consumed-event placeholder, as `participations_events.py` does for
participations; nothing emits it yet. The blocks epic (story 12-1) takes the declaration over into
its own module and deletes this file and the `blocks` entry that registers it.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

BLOCK_CREATED: Final = "blocks.block.created"
BLOCK_CREATED_VERSION: Final = 1

BLOCKS_PLACEHOLDER_EVENTS: Final = (EventDefinition(BLOCK_CREATED, BLOCK_CREATED_VERSION),)
