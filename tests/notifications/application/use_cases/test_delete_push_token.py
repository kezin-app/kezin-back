import asyncio
from uuid import UUID, uuid4

import pytest

from app.modules.notifications.application.use_cases.delete_push_token import (
    DeletePushTokenUseCase,
)


class _Tokens:
    def __init__(self, existed: bool) -> None:
        self.existed = existed
        self.deleted: list[UUID] = []

    async def delete_for_session(self, session_id: UUID) -> bool:
        self.deleted.append(session_id)
        return self.existed


class _UnitOfWork:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        raise AssertionError("not used")


@pytest.mark.parametrize(("existed", "commits"), [(True, 1), (False, 0)])
def test_the_sessions_token_is_deleted_idempotently(existed: bool, commits: int) -> None:
    session_id = uuid4()
    tokens, unit_of_work = _Tokens(existed), _UnitOfWork()

    asyncio.run(DeletePushTokenUseCase(tokens, unit_of_work).execute(session_id))  # type: ignore[arg-type]

    assert tokens.deleted == [session_id]
    assert unit_of_work.commits == commits
