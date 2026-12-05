from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Block:
    """One user blocked by another; the blocker restricts what the blocked user sees and does
    towards the blocker (blocks.md §1.1)."""

    id: UUID
    blocker_id: UUID
    blocked_id: UUID
    created_at: datetime


class BlockDirection(StrEnum):
    """Side of a user in the staff view of blocks (blocks.admin.yaml; BRQ-13 S3 step 2):
    `by` lists the blocks the user made, `against` the blocks made against the user."""

    BY = "by"
    AGAINST = "against"
