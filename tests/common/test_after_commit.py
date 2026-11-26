import asyncio
import logging
from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.after_commit import register_after_commit
from app.core.database import SqlAlchemyUnitOfWork


class SessionStub:
    def __init__(self, *, commit_error: BaseException | None = None) -> None:
        self.info: dict[str, Any] = {}
        self.calls: list[str] = []
        self._commit_error = commit_error

    async def commit(self) -> None:
        self.calls.append("commit")
        if self._commit_error is not None:
            raise self._commit_error

    async def rollback(self) -> None:
        self.calls.append("rollback")


def _register(session: SessionStub, name: str, *, fails: bool = False) -> None:
    async def callback() -> None:
        session.calls.append(name)
        if fails:
            raise ConnectionError("synthetic redis outage")

    register_after_commit(cast(AsyncSession, session), callback)


def _unit_of_work(session: SessionStub) -> SqlAlchemyUnitOfWork:
    return SqlAlchemyUnitOfWork(cast(AsyncSession, session))


def test_callbacks_run_in_order_after_a_successful_commit_and_only_once() -> None:
    session = SessionStub()
    _register(session, "first")
    _register(session, "second")

    asyncio.run(_unit_of_work(session).commit())
    asyncio.run(_unit_of_work(session).commit())

    assert session.calls == ["commit", "first", "second", "commit"]


def test_a_rollback_drops_the_callbacks() -> None:
    session = SessionStub()
    _register(session, "callback")

    asyncio.run(_unit_of_work(session).rollback())
    asyncio.run(_unit_of_work(session).commit())

    assert session.calls == ["rollback", "commit"]


def test_a_failed_commit_drops_the_callbacks_and_raises() -> None:
    session = SessionStub(commit_error=RuntimeError("synthetic commit failure"))
    _register(session, "callback")

    with pytest.raises(RuntimeError):
        asyncio.run(_unit_of_work(session).commit())

    assert session.calls == ["commit"]
    assert session.info == {}


def test_a_failing_callback_is_logged_and_the_others_still_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = SessionStub()
    _register(session, "failing", fails=True)
    _register(session, "next")

    with caplog.at_level(logging.WARNING, logger="app.common.after_commit"):
        asyncio.run(_unit_of_work(session).commit())

    assert session.calls == ["commit", "failing", "next"]
    assert [record.getMessage() for record in caplog.records] == [
        "after_commit_callback_failed error=ConnectionError"
    ]
