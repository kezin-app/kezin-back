"""The sender cooldown projection from reports events over PostgreSQL (invitations.md §2, §6.2;
BRQ-07 A6, R5, AC8; BRQ-13 A25; AD-17). Subscribers are called directly with synthetic
envelopes; reports adds the real producer-consumer test."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.common.contracts import reports_events
from app.common.events.envelope import DomainEvent, EventEnvelope
from app.modules.invitations.application.subscribers import cooldown_projection_subscribers
from app.modules.invitations.infrastructure.persistence.sqlalchemy_invitation_repository import (
    SqlAlchemyInvitationCooldownRepository,
)
from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import (
    InvitationCooldownModel,
)
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)


class _Outbox:
    def __init__(self) -> None:
        self.names: list[str] = []

    async def emit(self, event: DomainEvent) -> Any:
        self.names.append(event.name)

    async def request_job(self, request: Any) -> UUID:
        return uuid4()


def _deliver(name: str, version: int, payload: dict[str, Any], outbox: _Outbox) -> None:
    subscribers = cooldown_projection_subscribers(
        SqlAlchemyInvitationCooldownRepository,
        lambda _s: outbox,  # type: ignore[arg-type, return-value]
    )
    subscriber = next(s for s in subscribers if (s.event_name, s.event_version) == (name, version))
    envelope = EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=NOW,
        aggregate_type="x",
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=payload,
    )

    async def run(session: Any) -> None:
        await subscriber.handle(envelope, session)
        await session.commit()

    run_db_operation(run)


def _rows(user_id: UUID) -> dict[UUID, tuple[str, str, str | None]]:
    async def read(session: Any) -> dict[UUID, tuple[str, str, str | None]]:
        result = await session.execute(
            select(InvitationCooldownModel).where(InvitationCooldownModel.user_id == user_id)
        )
        return {r.decision_id: (r.source, r.status, r.lift_reason) for r in result.scalars()}

    return run_db_operation(read)


def test_reports_events_create_and_end_rows_idempotently_and_several_may_be_active() -> None:
    user_id, decision, action = uuid4(), uuid4(), uuid4()
    outbox = _Outbox()
    applied = {
        "automated_decision_id": str(decision),
        "user_id": str(user_id),
        "decision_type": "invitation_cooldown",
        "applied_at": NOW.isoformat(),
        "ends_at": (NOW + timedelta(days=30)).isoformat(),
    }
    other_decision = {
        **applied,
        "automated_decision_id": str(uuid4()),
        "decision_type": "event_auto_hide",
    }
    moderator = {
        "action_id": str(action),
        "case_id": None,
        "action_type": "restrict",
        "restriction_kind": "invitation_cooldown",
        "subject_user_id": str(user_id),
        "starts_at": NOW.isoformat(),
        "ends_at": (NOW + timedelta(days=7)).isoformat(),
    }
    name = reports_events.AUTOMATED_DECISION_APPLIED
    version = reports_events.AUTOMATED_DECISION_APPLIED_VERSION

    _deliver(name, version, applied, outbox)
    _deliver(name, version, applied, outbox)
    _deliver(name, version, other_decision, outbox)
    _deliver(
        reports_events.MODERATION_ACTION_APPLIED,
        reports_events.MODERATION_ACTION_APPLIED_VERSION,
        moderator,
        outbox,
    )
    _deliver(
        reports_events.MODERATION_ACTION_APPLIED,
        reports_events.MODERATION_ACTION_APPLIED_VERSION,
        {**moderator, "action_id": str(uuid4()), "restriction_kind": "approval_only_joining"},
        outbox,
    )

    assert _rows(user_id) == {
        decision: ("automated", "active", None),
        action: ("moderator", "active", None),
    }
    assert outbox.names == ["invitations.sender_restriction.applied"] * 2

    _deliver(
        reports_events.AUTOMATED_DECISION_LIFTED,
        reports_events.AUTOMATED_DECISION_LIFTED_VERSION,
        {
            "automated_decision_id": str(decision),
            "user_id": str(user_id),
            "decision_type": "invitation_cooldown",
            "lift_reason": "moderator_lifted",
            "lifted_at": NOW.isoformat(),
        },
        outbox,
    )
    _deliver(
        reports_events.MODERATION_ACTION_ENDED,
        reports_events.MODERATION_ACTION_ENDED_VERSION,
        {
            "action_id": str(action),
            "restriction_kind": "invitation_cooldown",
            "lift_reason": "expired",
            "ended_at": NOW.isoformat(),
        },
        outbox,
    )
    _deliver(
        reports_events.MODERATION_ACTION_ENDED,
        reports_events.MODERATION_ACTION_ENDED_VERSION,
        {
            "action_id": str(action),
            "restriction_kind": "invitation_cooldown",
            "lift_reason": "expired",
            "ended_at": NOW.isoformat(),
        },
        outbox,
    )

    assert _rows(user_id) == {
        decision: ("automated", "ended", "moderator_lifted"),
        action: ("moderator", "ended", "expired"),
    }
    assert outbox.names.count("invitations.sender_restriction.lifted") == 2
