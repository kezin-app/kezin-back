"""The worker commits a job and a delivery through the unit of work, so the after-commit
callbacks their handlers register run once the commit succeeded, and never otherwise."""

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from types import SimpleNamespace, TracebackType
from typing import Any, cast
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.after_commit import register_after_commit
from app.common.events.envelope import EventDefinition, EventEnvelope
from app.common.events.jobs import JobDefinition
from app.common.events.registry import EventRegistry, SubscriberRegistry
from app.common.events.subscriber import Subscriber
from app.core.jobs import JobRunner
from app.core.outbox.delivery import DeliveryOutcome, EventDelivery

NOTE_CREATED = "tests.note.created"
EVENTS = EventRegistry.build({"tests": (EventDefinition(NOTE_CREATED),)})


class SessionStub:
    """One worker session: records the order of the commit and the callbacks."""

    def __init__(self, calls: list[str], *, commit_error: BaseException | None = None) -> None:
        self.info: dict[str, Any] = {}
        self.calls = calls
        self._commit_error = commit_error
        self._outbox_id = uuid4()

    async def __aenter__(self) -> SessionStub:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.calls.append("close")

    async def commit(self) -> None:
        self.calls.append("commit")
        if self._commit_error is not None:
            raise self._commit_error

    async def scalar(self, _statement: Any) -> Any:
        """The outbox row of the delivery, then the inserted inbox row."""
        if "event" not in self.calls:
            self.calls.append("event")
            return SimpleNamespace(
                outbox_id=self._outbox_id,
                name=NOTE_CREATED,
                version=1,
                occurred_at=datetime(2026, 11, 27, 9, 0, tzinfo=UTC),
                aggregate_type="note",
                aggregate_id=uuid4(),
                aggregate_seq=1,
                payload={},
            )
        return self._outbox_id


def _session_maker(session: SessionStub) -> async_sessionmaker[AsyncSession]:
    return cast(async_sessionmaker[AsyncSession], lambda: session)


def _register(session: AsyncSession, calls: list[str]) -> None:
    async def callback() -> None:
        calls.append("callback")

    register_after_commit(session, callback)


def _job(calls: list[str], *, fails: bool = False) -> JobDefinition:
    async def handler(session: AsyncSession, _args: Mapping[str, Any]) -> None:
        calls.append("handler")
        _register(session, calls)
        if fails:
            raise RuntimeError("synthetic handler failure")

    return JobDefinition(name="tests.callback", handler=handler)


def _run_job(session: SessionStub, job: JobDefinition) -> None:
    asyncio.run(
        JobRunner(_session_maker(session)).run(job, {}, outbox_id=None, previous_attempts=0)
    )


def test_a_job_runs_its_after_commit_callbacks_after_the_commit() -> None:
    calls: list[str] = []

    _run_job(SessionStub(calls), _job(calls))

    assert calls == ["handler", "commit", "callback", "close"]


def test_a_failed_job_handler_commits_nothing_and_runs_no_callback() -> None:
    calls: list[str] = []

    with pytest.raises(RuntimeError):
        _run_job(SessionStub(calls), _job(calls, fails=True))

    assert calls == ["handler", "close"]


def test_a_failed_job_commit_drops_the_callbacks() -> None:
    calls: list[str] = []
    session = SessionStub(calls, commit_error=ConnectionError("synthetic commit failure"))

    with pytest.raises(ConnectionError):
        _run_job(session, _job(calls))

    assert calls == ["handler", "commit", "close"]
    assert session.info == {}


class CallbackSubscriber(Subscriber):
    name = "tests.callback"
    event_name = NOTE_CREATED

    def __init__(self, calls: list[str], *, fails: bool = False) -> None:
        self._calls = calls
        self._fails = fails

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        self._calls.append("handler")
        _register(session, self._calls)
        if self._fails:
            raise RuntimeError("synthetic subscriber failure")


def _deliver(session: SessionStub, subscriber: Subscriber) -> DeliveryOutcome:
    delivery = EventDelivery(
        _session_maker(session), SubscriberRegistry.build([subscriber], EVENTS)
    )
    return asyncio.run(
        delivery.deliver(
            subscriber=subscriber.name,
            outbox_id=uuid4(),
            event_name=NOTE_CREATED,
            previous_attempts=0,
        )
    )


def test_a_delivery_runs_its_after_commit_callbacks_after_the_commit() -> None:
    calls: list[str] = []

    outcome = _deliver(SessionStub(calls), CallbackSubscriber(calls))

    assert outcome is DeliveryOutcome.DELIVERED
    assert calls == ["event", "handler", "commit", "callback", "close"]


def test_a_failed_delivery_commits_nothing_and_runs_no_callback() -> None:
    calls: list[str] = []

    with pytest.raises(RuntimeError):
        _deliver(SessionStub(calls), CallbackSubscriber(calls, fails=True))

    assert calls == ["event", "handler", "close"]


def test_a_failed_delivery_commit_drops_the_callbacks() -> None:
    calls: list[str] = []
    session = SessionStub(calls, commit_error=ConnectionError("synthetic commit failure"))

    with pytest.raises(ConnectionError):
        _deliver(session, CallbackSubscriber(calls))

    assert calls == ["event", "handler", "commit", "close"]
    assert session.info == {}
