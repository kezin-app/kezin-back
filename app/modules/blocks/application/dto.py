from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.common.contracts.people import PersonRefValue
from app.common.pagination.schemas import PaginationMeta
from app.modules.blocks.domain.entities import Block


@dataclass(frozen=True, slots=True)
class BlockEntryDto:
    """A block with the person it blocks."""

    block: Block
    blocked_user: PersonRefValue


@dataclass(frozen=True, slots=True)
class CreatedBlockDto:
    """`created` is False when the pair was already blocked and the existing block is returned."""

    entry: BlockEntryDto
    created: bool


@dataclass(frozen=True, slots=True)
class BlockEntryPageDto:
    items: tuple[BlockEntryDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class AdminBlockItemDto:
    """A block with both parties, for the staff profile (blocks.admin.yaml `AdminBlockItem`)."""

    block: Block
    blocker: PersonRefValue
    blocked: PersonRefValue


@dataclass(frozen=True, slots=True)
class AdminBlockPageDto:
    items: tuple[AdminBlockItemDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class UserDeletedDto:
    """`users.user.deleted` v2: the account is erased at `deleted_at`."""

    user_id: UUID
    deleted_at: datetime


@dataclass(frozen=True, slots=True)
class UserMergedDto:
    """`users.user.merged` v1: the provisional `user_id` was closed into `merged_into_user_id`."""

    user_id: UUID
    merged_into_user_id: UUID
