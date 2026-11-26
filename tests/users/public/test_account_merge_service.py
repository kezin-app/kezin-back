import asyncio
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.common.contracts.account_merge import AccountMergeNotAllowed
from app.modules.users.public.account_merge_service import UsersAccountMergeService
from tests.access_state import AccessStateStoreSpy
from tests.users.fakes import AccountHoldRepositoryFake, OutboxSpy, SessionServiceSpy


def test_the_service_runs_on_the_callers_session_and_refuses_a_self_merge() -> None:
    holds = AccountHoldRepositoryFake()
    sessions_seen: list[object] = []

    def holds_for(session: object) -> AccountHoldRepositoryFake:
        sessions_seen.append(session)
        return holds

    service = UsersAccountMergeService(
        holds_for=holds_for,
        outbox_for=lambda session: OutboxSpy(),
        sessions=cast(Any, SessionServiceSpy()),
        access_state=AccessStateStoreSpy(),
    )
    caller_session = AsyncMock()
    user_id = uuid4()

    with pytest.raises(AccountMergeNotAllowed):
        asyncio.run(service.close_provisional_account(caller_session, user_id, user_id))

    assert sessions_seen == [caller_session]
    assert holds.locked == []
