"""Names and versions of the blocks events other modules subscribe to (`_events.md`).

Blocks declares and emits them in `app/modules/blocks/domain/events.py`; a unit test compares the
two. The constants live here so a consumer (invitations) subscribes without importing blocks.
"""

from typing import Final

BLOCK_CREATED: Final = "blocks.block.created"
BLOCK_CREATED_VERSION: Final = 1
