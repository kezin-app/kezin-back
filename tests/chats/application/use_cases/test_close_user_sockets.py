"""`CloseUserSocketsUseCase` (story 19-9; chats.md §6.2; rubric F20; Decision D-CHT-55)."""

import asyncio
from uuid import uuid4

from app.modules.chats.application.use_cases.close_user_sockets import CloseUserSocketsUseCase
from tests.chats.fakes import AfterCommitRecorder, FakeRealtimeStore


def test_the_close_is_published_on_the_users_channel_only_after_the_commit() -> None:
    realtime, after_commit = FakeRealtimeStore(), AfterCommitRecorder()
    user = uuid4()

    asyncio.run(CloseUserSocketsUseCase(realtime, after_commit).execute(user, 4403))

    assert realtime.published == []
    asyncio.run(after_commit.commit())
    assert [(f.user_id, dict(f.frame)) for f in realtime.published] == [
        (user, {"type": "socket_close", "code": 4403})
    ]


def test_a_redis_failure_after_the_commit_is_logged_not_raised() -> None:
    realtime, after_commit = FakeRealtimeStore(fail_publish=True), AfterCommitRecorder()

    asyncio.run(CloseUserSocketsUseCase(realtime, after_commit).execute(uuid4(), 4403))
    asyncio.run(after_commit.commit())

    assert realtime.published == []
