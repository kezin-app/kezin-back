from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Block:
    """One user blocked by another; the blocker restricts what the blocked user sees and does
    towards the blocker (blocks.md §1.1)."""

    id: UUID
    blocker_id: UUID
    blocked_id: UUID
    created_at: datetime
