import asyncio
from uuid import uuid4

from app.modules.users.infrastructure.integrations.empty_block_reader import EmptyBlockReader

READER = EmptyBlockReader()


def test_nobody_has_blocked_anybody() -> None:
    blocker_id, blocked_id = uuid4(), uuid4()

    assert asyncio.run(READER.has_blocked(blocker_id, blocked_id)) is False
    assert asyncio.run(READER.has_blocked_batch([(blocker_id, blocked_id)])) == frozenset()
    assert asyncio.run(READER.get_blocker_ids(blocked_id)) == frozenset()
    assert asyncio.run(READER.get_blocked_ids(blocker_id)) == frozenset()
