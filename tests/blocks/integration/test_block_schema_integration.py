"""The `block` table and `SqlAlchemyBlockRepository` over PostgreSQL (`blocks.md` §2.1; BRQ-11
4.7, R6)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from app.modules.blocks.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyBlockRepository,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


async def _refused(session_maker: SessionMaker, model: BlockModel, constraint: str) -> None:
    async with session_maker() as session:
        session.add(model)
        with pytest.raises(IntegrityError) as raised:
            await session.flush()
        await session.rollback()
    assert constraint in str(raised.value)


@_async_test
async def test_the_table_has_its_indexes_and_no_foreign_key(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        indexes = {
            row[0]
            for row in await session.execute(
                text("SELECT indexname FROM pg_indexes WHERE tablename = 'block'")
            )
        }
        foreign_keys = (
            await session.execute(
                text(
                    "SELECT count(*) FROM information_schema.table_constraints "
                    "WHERE table_name = 'block' AND constraint_type = 'FOREIGN KEY'"
                )
            )
        ).scalar_one()

    assert indexes == {"pk_block", "uq_block_pair", "ix_block_blocked", "ix_block_blocker_created"}
    assert foreign_keys == 0


@_async_test
async def test_a_pair_is_unique_and_a_self_block_is_refused(
    integration_session_maker: SessionMaker,
) -> None:
    blocker, blocked = uuid4(), uuid4()
    async with integration_session_maker() as session:
        session.add(BlockModel(blocker_id=blocker, blocked_id=blocked))
        await session.commit()

    await _refused(
        integration_session_maker,
        BlockModel(blocker_id=blocker, blocked_id=blocked),
        "uq_block_pair",
    )
    await _refused(
        integration_session_maker,
        BlockModel(blocker_id=blocker, blocked_id=blocker),
        "ck_block_not_self",
    )
    async with integration_session_maker() as session:
        session.add(BlockModel(blocker_id=blocked, blocked_id=blocker))
        await session.commit()  # the reverse pair is a different row


@_async_test
async def test_insert_if_absent_returns_the_new_row_once_and_get_finds_it(
    integration_session_maker: SessionMaker,
) -> None:
    blocker, blocked = uuid4(), uuid4()
    async with integration_session_maker() as session:
        repository = SqlAlchemyBlockRepository(session)
        first = await repository.insert_if_absent(blocker, blocked, created_at=NOW)
        second = await repository.insert_if_absent(blocker, blocked, created_at=NOW)
        found = await repository.get(blocker, blocked)
        reverse = await repository.get(blocked, blocker)
        await session.commit()

    assert first is not None
    assert (first.blocker_id, first.blocked_id, first.created_at) == (blocker, blocked, NOW)
    assert second is None
    assert found == first
    assert reverse is None


@_async_test
async def test_concurrent_inserts_of_one_pair_create_one_row(
    integration_session_maker: SessionMaker,
) -> None:
    blocker, blocked = uuid4(), uuid4()

    async def attempt() -> UUID | None:
        async with integration_session_maker() as session:
            created = await SqlAlchemyBlockRepository(session).insert_if_absent(
                blocker, blocked, created_at=NOW
            )
            await session.commit()
            return created.id if created else None

    results = await asyncio.gather(attempt(), attempt(), attempt())

    assert len([result for result in results if result is not None]) == 1
