"""The approval-only restriction projection from reports events over PostgreSQL
(participations.md §2, §6.2; BRQ-02 S3 steps 2-5; BRQ-11 A10, AC9; BRQ-13 S2; AD-17).
Subscribers are called directly with synthetic envelopes."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.common.contracts import reports_events
from app.common.events.envelope import DomainEvent, EventEnvelope
from app.modules.participations.application.subscribers import (
    restriction_projection_subscribers,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ReliabilityRestrictionModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_reliability_repository import (  # noqa: E501
    SqlAlchemyReliabilityRepository,
)
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)
APPLIED = "participations.restriction.applied"
LIFTED = "participations.restriction.lifted"


class _Outbox:
    def __init__(self) -> None:
        self.names: list[str] = []

    async def emit(self, event: DomainEvent) -> Any:
        self.names.append(event.name)

    async def request_job(self, request: Any) -> UUID:
        return uuid4()


def _deliver(name: str, version: int, payload: dict[str, Any], outbox: _Outbox) -> None:
    subscribers = restriction_projection_subscribers(
        SqlAlchemyReliabilityRepository,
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


def _rows(user_id: UUID) -> dict[UUID, tuple[str, str, str | None, int | None]]:
    async def read(session: Any) -> dict[UUID, tuple[str, str, str | None, int | None]]:
        result = await session.execute(
            select(ReliabilityRestrictionModel).where(
                ReliabilityRestrictionModel.user_id == user_id
            )
        )
        return {
            r.decision_id: (r.source, r.status, r.lift_reason, r.metric_percent)
            for r in result.scalars()
        }

    return run_db_operation(read)


def _active(user_id: UUID) -> set[UUID]:
    async def read(session: Any) -> set[UUID]:
        rows = await SqlAlchemyReliabilityRepository(session).list_active_restrictions(
            user_id, datetime.now(UTC)
        )
        return {row.decision_id for row in rows}

    return run_db_operation(read)


def _automated(user_id: UUID, decision: UUID, **extra: Any) -> dict[str, Any]:
    return {
        "automated_decision_id": str(decision),
        "user_id": str(user_id),
        "decision_type": "approval_only_joining",
        "metric_value": 40,
        "unit": "percent",
        "applied_at": NOW.isoformat(),
        "ends_at": None,
        **extra,
    }


def _moderator(user_id: UUID, action: UUID, **extra: Any) -> dict[str, Any]:
    return {
        "action_id": str(action),
        "case_id": str(uuid4()),
        "action_type": "restrict",
        "restriction_kind": "approval_only_joining",
        "subject_user_id": str(user_id),
        "rule_code": "no_show_pattern",
        "starts_at": NOW.isoformat(),
        "ends_at": (NOW + timedelta(days=7)).isoformat(),
        "occurred_at": NOW.isoformat(),
        **extra,
    }


def test_rows_are_created_idempotently_and_several_may_be_active() -> None:
    user_id, decision, action = uuid4(), uuid4(), uuid4()
    outbox = _Outbox()
    automated = (
        reports_events.AUTOMATED_DECISION_APPLIED,
        reports_events.AUTOMATED_DECISION_APPLIED_VERSION,
    )
    moderation = (
        reports_events.MODERATION_ACTION_APPLIED,
        reports_events.MODERATION_ACTION_APPLIED_VERSION,
    )

    _deliver(*automated, _automated(user_id, decision), outbox)
    _deliver(*automated, _automated(user_id, decision), outbox)
    _deliver(*automated, _automated(user_id, uuid4(), decision_type="invitation_cooldown"), outbox)
    _deliver(*moderation, _moderator(user_id, action), outbox)
    _deliver(
        *moderation, _moderator(user_id, uuid4(), restriction_kind="invitation_cooldown"), outbox
    )
    _deliver(
        *moderation,
        _moderator(user_id, uuid4(), ends_at=(NOW - timedelta(minutes=1)).isoformat()),
        outbox,
    )

    rows = _rows(user_id)
    assert rows[decision] == ("automated", "active", None, 40)
    assert rows[action] == ("moderator", "active", None, None)
    assert len(rows) == 3
    # The row past its ends_at is not restricting even before reports' `ended` arrives.
    assert _active(user_id) == {decision, action}
    assert outbox.names == [APPLIED] * 3


def test_reports_lifts_end_the_matching_row_once_with_the_copied_reason() -> None:
    user_id, decision, action, other_action = uuid4(), uuid4(), uuid4(), uuid4()
    outbox = _Outbox()
    _deliver(
        reports_events.AUTOMATED_DECISION_APPLIED,
        reports_events.AUTOMATED_DECISION_APPLIED_VERSION,
        _automated(user_id, decision),
        outbox,
    )
    for moderation_action in (action, other_action):
        _deliver(
            reports_events.MODERATION_ACTION_APPLIED,
            reports_events.MODERATION_ACTION_APPLIED_VERSION,
            _moderator(user_id, moderation_action),
            outbox,
        )
    lifted = {
        "automated_decision_id": str(decision),
        "user_id": str(user_id),
        "decision_type": "approval_only_joining",
        "lift_reason": "metric_recovered",
        "lifted_at": NOW.isoformat(),
    }
    reverted = {
        "action_id": str(uuid4()),
        "reverted_action_id": str(action),
        "restriction_kind": "approval_only_joining",
        "subject_user_id": str(user_id),
        "lift_reason": "appeal_upheld",
        "occurred_at": NOW.isoformat(),
    }
    ended = {
        "action_id": str(other_action),
        "action_type": "restrict",
        "restriction_kind": "approval_only_joining",
        "subject_user_id": str(user_id),
        "lift_reason": "expired",
        "ended_at": NOW.isoformat(),
    }

    for _ in range(2):
        _deliver(
            reports_events.AUTOMATED_DECISION_LIFTED,
            reports_events.AUTOMATED_DECISION_LIFTED_VERSION,
            lifted,
            outbox,
        )
        _deliver(
            reports_events.MODERATION_ACTION_REVERTED,
            reports_events.MODERATION_ACTION_REVERTED_VERSION,
            reverted,
            outbox,
        )
        _deliver(
            reports_events.MODERATION_ACTION_ENDED,
            reports_events.MODERATION_ACTION_ENDED_VERSION,
            ended,
            outbox,
        )

    rows = _rows(user_id)
    assert rows[decision][1:3] == ("lifted", "metric_recovered")
    assert rows[action][1:3] == ("lifted", "appeal_upheld")
    assert rows[other_action][1:3] == ("lifted", "expired")
    assert _active(user_id) == set()
    assert outbox.names == [APPLIED] * 3 + [LIFTED] * 3
