"""The expiry job and the cancel reaction over PostgreSQL (invitations.md §6.2, §7; BRQ-07 R11,
AC15, A3; BRQ-12 A11). Subscribers are called directly with a synthetic envelope."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.common.events.envelope import EventEnvelope
from app.common.events.jobs import JobRequest
from app.modules.invitations.application.jobs import expire_links_at_start_job
from app.modules.invitations.application.subscribers import (
    expire_on_cancelled_subscriber,
    request_expiry_on_changed_subscriber,
    request_expiry_on_published_subscriber,
)
from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import PrivateLinkModel
from app.modules.invitations.infrastructure.persistence.sqlalchemy_private_link_repository import (
    SqlAlchemyPrivateLinkRepository,
)
from tests.integration_helpers import run_db_operation
from tests.invitations.integration.support import FakeEventReader, make_event_facts

pytestmark = pytest.mark.integration


def _link(event_id: UUID) -> UUID:
    link = PrivateLinkModel(event_id=event_id, created_by=uuid4())

    async def write(session: Any) -> None:
        session.add(link)
        await session.commit()

    run_db_operation(write)
    return link.id


def _state(link_id: UUID) -> tuple[str, str | None]:
    async def read(session: Any) -> tuple[str, str | None]:
        row = (
            await session.execute(select(PrivateLinkModel).where(PrivateLinkModel.id == link_id))
        ).scalar_one()
        return row.status, row.expired_reason

    return run_db_operation(read)


def _run_job(events: FakeEventReader, event_id: UUID, start_at: datetime) -> None:
    job = expire_links_at_start_job(
        links_for=SqlAlchemyPrivateLinkRepository, events_for=lambda _s: events
    )

    async def run(session: Any) -> None:
        await job.handler(session, {"event_id": str(event_id), "start_at": start_at.isoformat()})
        await session.commit()

    run_db_operation(run)


def test_the_job_expires_the_link_only_for_the_current_start_and_not_while_frozen() -> None:
    events = FakeEventReader()
    event = events.add(make_event_facts(organizer_id=uuid4()))
    link_id = _link(event.event_id)

    _run_job(events, event.event_id, event.start_at + timedelta(days=1))
    assert _state(link_id) == ("active", None)
    frozen = make_event_facts(
        organizer_id=event.organizer_id,
        event_id=event.event_id,
        state="hidden",
        start_at=event.start_at,
    )
    events.events[event.event_id] = frozen
    _run_job(events, event.event_id, event.start_at)
    assert _state(link_id) == ("active", None)
    events.events[event.event_id] = event
    _run_job(events, event.event_id, event.start_at)

    assert _state(link_id) == ("expired", "event_started")
    _run_job(events, event.event_id, event.start_at)


class _Outbox:
    def __init__(self) -> None:
        self.requests: list[JobRequest] = []

    async def request_job(self, request: JobRequest) -> UUID:
        self.requests.append(request)
        return uuid4()


def _envelope(payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name="x.y.z",
        version=2,
        occurred_at=datetime.now(UTC),
        aggregate_type="event",
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=payload,
    )


def test_publish_and_change_of_a_private_event_request_the_job_at_the_start_and_cancel_expires_the_link() -> (
    None
):
    import asyncio

    outbox = _Outbox()
    event_id, start = uuid4(), datetime(2027, 1, 5, 12, 0, tzinfo=UTC)
    published = request_expiry_on_published_subscriber(lambda _s: outbox)  # type: ignore[arg-type, return-value]
    changed = request_expiry_on_changed_subscriber(lambda _s: outbox)  # type: ignore[arg-type, return-value]

    async def scenario() -> None:
        base = {"event_id": str(event_id), "type": "private"}
        await published.handle(_envelope({**base, "start_at": start.isoformat()}), None)  # type: ignore[arg-type]
        await published.handle(
            _envelope({"event_id": str(event_id), "type": "public", "start_at": start.isoformat()}),
            None,  # type: ignore[arg-type]
        )
        moved = start + timedelta(days=1)
        await changed.handle(
            _envelope(
                {**base, "changed_fields": ["title"], "new": {"start_at": moved.isoformat()}}
            ),
            None,  # type: ignore[arg-type]
        )
        await changed.handle(
            _envelope(
                {**base, "changed_fields": ["start_at"], "new": {"start_at": moved.isoformat()}}
            ),
            None,  # type: ignore[arg-type]
        )

    asyncio.run(scenario())

    assert [(r.schedule_at, r.queueing_lock) for r in outbox.requests] == [
        (start, f"invitations.expire_links_at_start:{event_id}:{start.isoformat()}"),
        (
            start + timedelta(days=1),
            f"invitations.expire_links_at_start:{event_id}:{(start + timedelta(days=1)).isoformat()}",
        ),
    ]

    cancelled_event = uuid4()
    link_id = _link(cancelled_event)
    subscriber = expire_on_cancelled_subscriber(SqlAlchemyPrivateLinkRepository)

    async def cancel(session: Any) -> None:
        envelope = _envelope(
            {"event_id": str(cancelled_event), "cancelled_at": datetime.now(UTC).isoformat()}
        )
        await subscriber.handle(envelope, session)
        await subscriber.handle(envelope, session)
        await session.commit()

    run_db_operation(cancel)

    assert _state(link_id) == ("expired", "event_cancelled")
