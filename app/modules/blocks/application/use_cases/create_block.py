from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.blocks.application.dto import BlockEntryDto, CreatedBlockDto
from app.modules.blocks.domain.events import block_created_event
from app.modules.blocks.domain.exceptions import (
    BlockTargetNotAllowedError,
    BlockTargetNotFoundError,
    CannotBlockSelfError,
)
from app.modules.blocks.domain.interfaces.repositories import BlockRepository, UnitOfWork

_UNAVAILABLE_STATUSES = frozenset({"deleted", "deletion_requested"})


class CreateBlockUseCase:
    """`blocks_create_block` (blocks.yaml; BRQ-11 S3, R6, A4, A13, 4.2; BRQ-09 S3; Decision D-22).

    Order: `CANNOT_BLOCK_SELF` from the token user id, then the target account (missing, deleted or
    deletion-pending is `BLOCK_TARGET_NOT_FOUND`, a staff account `BLOCK_TARGET_NOT_ALLOWED`; a
    banned or suspended user can be blocked), then `INSERT ... ON CONFLICT DO NOTHING`: the unique
    pair is the only lock, so two concurrent requests give one new row and one existing row. A new
    row writes `blocks.block.created` in the same transaction; an existing one writes nothing.
    The person reference is read before the commit, so a failing read commits nothing. The clock
    is read once. No notification, no phone check, no Idempotency-Key (D-22, BRQ-01 R6).
    """

    def __init__(
        self,
        blocks: BlockRepository,
        accounts: AccountReader,
        people: PersonReader,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._blocks = blocks
        self._accounts = accounts
        self._people = people
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, blocker_id: UUID, blocked_id: UUID) -> CreatedBlockDto:
        if blocked_id == blocker_id:
            raise CannotBlockSelfError()
        account = await self._accounts.get_account_summary(blocked_id)
        if account is None or account.status in _UNAVAILABLE_STATUSES:
            raise BlockTargetNotFoundError()
        if account.role != "user":
            raise BlockTargetNotAllowedError()
        now = self._clock()
        block = await self._blocks.insert_if_absent(blocker_id, blocked_id, created_at=now)
        created = block is not None
        if block is None:
            block = await self._blocks.get(blocker_id, blocked_id)
        if block is None:
            # The pair was removed between the conflict and the read: block again.
            block = await self._blocks.insert_if_absent(blocker_id, blocked_id, created_at=now)
            created = block is not None
        if block is None:
            raise BlockTargetNotFoundError()
        if created:
            await self._outbox.emit(block_created_event(block))
        person = (await self._people.get_person_refs([blocked_id])).get(blocked_id)
        if person is None:
            raise BlockTargetNotFoundError()
        await self._unit_of_work.commit()
        return CreatedBlockDto(
            entry=BlockEntryDto(block=block, blocked_user=person), created=created
        )
