from dataclasses import dataclass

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
