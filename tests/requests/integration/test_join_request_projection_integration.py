"""The join request projection over PostgreSQL (CAP-4; BRQ-05 S2.1-S2.3, R15, A5; requests.md §3).
Participations does not exist yet: subscribers are called directly with envelopes shaped as the
placeholders of `_events.md`."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.common.contracts import participations_events as participations
from app.common.events.envelope import EventEnvelope
from app.modules.requests.application.subscribers import join_request_subscribers
from app.modules.requests.infrastructure.persistence.sqlalchemy_models import (
    RequestModel,
    RequestTimelineEntryModel,
)
from app.modules.requests.infrastructure.persistence.sqlalchemy_request_projection_repository import (  # noqa: E501
    SqlAlchemyRequestProjectionRepository,
)
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

T0 = datetime.now(UTC).replace(microsecond=0)


class _Accounts:
    def __init__(self, erased: Sequence[UUID] = ()) -> None:
        self._erased = set(erased)

    async def filter_erased(self, user_ids: Sequence[UUID]) -> list[UUID]:
        return [u for u in user_ids if u in self._erased]


class _Events:
    async def get_event(self, event_id: UUID) -> None:
        return None


def _deliver(
    name: str,
    version: int,
    payload: dict[str, Any],
    *,
    seq: int,
    outbox_id: UUID | None = None,
    erased: Sequence[UUID] = (),
) -> UUID:
    accounts = _Accounts(erased)
    subscribers = join_request_subscribers(
        SqlAlchemyRequestProjectionRepository,
        lambda _s: accounts,  # type: ignore[arg-type, return-value]
        _Events(),  # type: ignore[arg-type]
    )
    subscriber = next(s for s in subscribers if (s.event_name, s.event_version) == (name, version))
    envelope = EventEnvelope(
        outbox_id=outbox_id or uuid4(),
        name=name,
        version=version,
        occurred_at=T0,
        aggregate_type="join_request",
        aggregate_id=uuid4(),
        aggregate_seq=seq,
        payload=payload,
    )

    async def run(session: Any) -> None:
        await subscriber.handle(envelope, session)
        await session.commit()

    run_db_operation(run)
    return envelope.outbox_id


def _row(request_id: UUID) -> tuple[str, str, str | None, datetime | None, int] | None:
    async def read(session: Any) -> Any:
        model = (
            await session.execute(select(RequestModel).where(RequestModel.id == request_id))
        ).scalar_one_or_none()
        if model is None:
            return None
        return (
            model.status,
            model.status_detail,
            model.reason_code,
            model.completed_at,
            model.source_aggregate_seq,
        )

    return run_db_operation(read)


def _timeline(request_id: UUID) -> list[str]:
    async def read(session: Any) -> list[str]:
        result = await session.execute(
            select(RequestTimelineEntryModel.status_detail)
            .where(RequestTimelineEntryModel.request_id == request_id)
            .order_by(RequestTimelineEntryModel.occurred_at, RequestTimelineEntryModel.id)
        )
        return list(result.scalars())

    return run_db_operation(read)


def _at(minutes: int) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat()


def _base(request_id: UUID, user_id: UUID, event_id: UUID) -> dict[str, Any]:
    return {
        "request_id": str(request_id),
        "requester_id": str(user_id),
        "event_id": str(event_id),
    }


def test_pending_then_waitlisted_then_promoted_and_replay_changes_nothing() -> None:
    request_id, user_id, event_id = uuid4(), uuid4(), uuid4()
    base = _base(request_id, user_id, event_id)
    created = _deliver(
        participations.JOIN_REQUEST_CREATED,
        participations.JOIN_REQUEST_CREATED_VERSION,
        {**base, "event_title": "Board games night", "created_at": _at(0)},
        seq=1,
    )
    assert _row(request_id) == ("under_review", "pending", None, None, 1)

    _deliver(
        participations.JOIN_REQUEST_APPROVED,
        participations.JOIN_REQUEST_APPROVED_VERSION,
        {**base, "outcome": "waitlisted", "decided_at": _at(1)},
        seq=2,
    )
    assert _row(request_id) == ("under_review", "approved_waitlisted", None, None, 2)

    # The waitlist entry has its own sequence: the state machine is the only guard.
    _deliver(
        participations.WAITLIST_PROMOTED,
        participations.WAITLIST_PROMOTED_VERSION,
        {
            "request_id": str(request_id),
            "user_id": str(user_id),
            "event_id": str(event_id),
            "promoted_at": _at(2),
        },
        seq=1,
    )
    status, detail, _reason, completed_at, seq = _row(request_id)  # type: ignore[misc]
    assert (status, detail, seq) == ("approved", "approved", 2)
    assert completed_at == T0 + timedelta(minutes=2)

    # A replay of `created` (same outbox id, older seq) adds nothing and moves nothing.
    _deliver(
        participations.JOIN_REQUEST_CREATED,
        participations.JOIN_REQUEST_CREATED_VERSION,
        {**base, "event_title": "Board games night", "created_at": _at(0)},
        seq=1,
        outbox_id=created,
    )
    assert _row(request_id)[:2] == ("approved", "approved")  # type: ignore[index]
    assert _timeline(request_id) == ["pending", "approved_waitlisted", "approved"]


def test_cancelled_is_terminal_and_an_older_event_only_adds_a_timeline_entry() -> None:
    request_id, user_id, event_id = uuid4(), uuid4(), uuid4()
    base = _base(request_id, user_id, event_id)
    _deliver(
        participations.JOIN_REQUEST_CREATED,
        participations.JOIN_REQUEST_CREATED_VERSION,
        {**base, "event_title": "Board games night", "created_at": _at(0)},
        seq=1,
    )
    _deliver(
        participations.JOIN_REQUEST_CANCELLED,
        participations.JOIN_REQUEST_CANCELLED_VERSION,
        {**base, "cancelled_at": _at(2)},
        seq=3,
    )
    # Arrives late with a lower seq: recorded on the timeline, the status stays cancelled.
    _deliver(
        participations.JOIN_REQUEST_APPROVED,
        participations.JOIN_REQUEST_APPROVED_VERSION,
        {**base, "outcome": "going", "decided_at": _at(1)},
        seq=2,
    )
    # A newer event cannot reopen a terminal state either.
    _deliver(
        participations.JOIN_REQUEST_EXPIRED,
        participations.JOIN_REQUEST_EXPIRED_VERSION,
        {**base, "reason": "event_started", "expired_at": _at(3)},
        seq=4,
    )
    status, detail, _reason, completed_at, seq = _row(request_id)  # type: ignore[misc]
    assert (status, detail, seq) == ("cancelled", "cancelled", 3)
    assert completed_at == T0 + timedelta(minutes=2)
    assert _timeline(request_id) == ["pending", "approved", "cancelled", "expired"]


def test_first_seen_event_creates_the_row_and_expiry_keeps_its_reason() -> None:
    request_id, user_id, event_id = uuid4(), uuid4(), uuid4()
    _deliver(
        participations.JOIN_REQUEST_EXPIRED,
        participations.JOIN_REQUEST_EXPIRED_VERSION,
        {**_base(request_id, user_id, event_id), "reason": "event_cancelled", "expired_at": _at(5)},
        seq=3,
    )
    status, detail, reason, completed_at, _seq = _row(request_id)  # type: ignore[misc]
    assert (status, detail, reason) == ("rejected", "expired", "event_cancelled")
    assert completed_at == T0 + timedelta(minutes=5)


def test_waitlist_events_ignore_rows_that_are_not_waitlisted_and_erased_users_are_dropped() -> None:
    request_id, user_id, event_id = uuid4(), uuid4(), uuid4()
    base = _base(request_id, user_id, event_id)
    _deliver(
        participations.JOIN_REQUEST_CREATED,
        participations.JOIN_REQUEST_CREATED_VERSION,
        {**base, "event_title": "Board games night", "created_at": _at(0)},
        seq=1,
    )
    _deliver(
        participations.WAITLIST_CLOSED,
        participations.WAITLIST_CLOSED_VERSION,
        {
            "request_id": str(request_id),
            "user_id": str(user_id),
            "event_id": str(event_id),
            "reason": "event_started",
            "closed_at": _at(1),
        },
        seq=5,
    )
    assert _row(request_id)[:2] == ("under_review", "pending")  # type: ignore[index]
    assert _timeline(request_id) == ["pending"]

    erased_request, erased_user = uuid4(), uuid4()
    _deliver(
        participations.JOIN_REQUEST_CREATED,
        participations.JOIN_REQUEST_CREATED_VERSION,
        {
            **_base(erased_request, erased_user, event_id),
            "event_title": "Board games night",
            "created_at": _at(0),
        },
        seq=1,
        erased=[erased_user],
    )
    assert _row(erased_request) is None
