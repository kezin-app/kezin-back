"""Reliability samples, recalculation and the real `ReliabilityReader` over PostgreSQL (BRQ-02 S3
steps 1-5, R4, AC5; BRQ-05 R10; BRQ-11 S4, A10; Q-PARTICIPATIONS-6; AD-17).

The subscribers and the job are the ones the composition root binds, and reports' real
`AutomatedDecisionService` answers, so a change on either side breaks these tests."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.attendances_events import (
    EVENT_EVALUATED,
    EVENT_EVALUATED_VERSION,
    RECORDING_CORRECTED,
    RECORDING_CORRECTED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.json_safe import to_json_safe
from app.core.dependencies import build_module_jobs, build_subscribers, get_reliability_reader
from app.core.outbox.models import OutboxEventModel
from app.modules.participations.application.subscribers import (
    SAMPLES_ON_CORRECTED_SUBSCRIBER,
    SAMPLES_ON_EVALUATED_SUBSCRIBER,
)
from app.modules.participations.domain.events import RECALCULATE_RELIABILITY_JOB_NAME
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    AttendanceConfirmationModel,
    ParticipationModel,
    ReliabilityRestrictionModel,
    ReliabilitySampleModel,
)
from tests.integration_helpers import seed_active_user
from tests.participations.integration.test_join_event_integration import _async_test

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
START = datetime.now(UTC).replace(microsecond=0) - timedelta(days=2)


def _evaluation(
    name: str,
    version: int,
    event_id: UUID,
    attended: list[UUID],
    *,
    recording_status: str = "recorded",
) -> EventEnvelope:
    at_field = "evaluated_at" if name == EVENT_EVALUATED else "corrected_at"
    payload = {
        "event_id": event_id,
        "organizer_id": uuid4(),
        "start_at": START,
        "recording_status": recording_status,
        "participant_user_ids": attended,
        "confirmations_count": 2,
        at_field: datetime.now(UTC),
    }
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=datetime.now(UTC),
        aggregate_type="event",
        aggregate_id=event_id,
        aggregate_seq=1,
        payload=json.loads(json.dumps(to_json_safe(payload, "payload"))),
    )


async def _deliver(maker: SessionMaker, name: str, envelope: EventEnvelope) -> None:
    subscriber = {item.name: item for item in build_subscribers()}[name]
    async with maker() as session:
        await subscriber.handle(envelope, session)
        await session.commit()


async def _participant(
    maker: SessionMaker,
    event_id: UUID,
    user_id: UUID,
    *,
    status: str = "going",
    left_at: datetime | None = None,
    confirmed: bool = True,
) -> None:
    participation_id = uuid4()
    async with maker() as session:
        session.add(
            ParticipationModel(
                id=participation_id,
                event_id=event_id,
                user_id=user_id,
                status=status,
                join_path="open",
                joined_at=START - timedelta(days=3),
                left_at=left_at,
                end_reason=None if left_at is None else "self",
            )
        )
        await session.flush()
        session.add(
            AttendanceConfirmationModel(
                participation_id=participation_id,
                event_id=event_id,
                user_id=user_id,
                status="confirmed" if confirmed else "reset",
                source="user",
                confirmed_at=START - timedelta(hours=5),
            )
        )
        await session.commit()


async def _samples(maker: SessionMaker, event_id: UUID) -> dict[UUID, tuple[bool, bool]]:
    async with maker() as session:
        rows = await session.scalars(
            select(ReliabilitySampleModel).where(ReliabilitySampleModel.event_id == event_id)
        )
        return {row.user_id: (row.attended, row.counted) for row in rows}


async def _seed_samples(
    maker: SessionMaker, user_id: UUID, attended: list[bool], days: int
) -> None:
    """Counted samples, newest first, the newest `days` days before START."""
    async with maker() as session:
        for offset, did_attend in enumerate(attended):
            session.add(
                ReliabilitySampleModel(
                    user_id=user_id,
                    event_id=uuid4(),
                    event_start_at=START - timedelta(days=days + offset),
                    attended=did_attend,
                    counted=True,
                )
            )
        await session.commit()


async def _recalculate(maker: SessionMaker, user_id: UUID) -> None:
    job = {job.name: job for job in build_module_jobs()}[RECALCULATE_RELIABILITY_JOB_NAME]
    async with maker() as session:
        await job.handler(session, {"user_id": str(user_id)})
        await session.commit()


async def _decision_events(maker: SessionMaker, user_id: UUID) -> list[OutboxEventModel]:
    async with maker() as session:
        rows = await session.scalars(
            select(OutboxEventModel)
            .where(
                OutboxEventModel.name.like("reports.automated_decision.%"),
                OutboxEventModel.payload["user_id"].astext == str(user_id),
            )
            .order_by(OutboxEventModel.occurred_at, OutboxEventModel.aggregate_seq)
        )
        return list(rows)


@_async_test
async def test_an_evaluation_samples_the_confirmed_participants_going_at_start(
    integration_session_maker: SessionMaker,
) -> None:
    maker, event_id = integration_session_maker, uuid4()
    came, missed, unconfirmed, left_before, left_after = (uuid4() for _ in range(5))
    await _participant(maker, event_id, came)
    await _participant(maker, event_id, missed)
    await _participant(maker, event_id, unconfirmed, confirmed=False)
    await _participant(
        maker, event_id, left_before, status="left", left_at=START - timedelta(hours=3)
    )
    await _participant(
        maker, event_id, left_after, status="left", left_at=START + timedelta(hours=1)
    )

    await _deliver(
        maker,
        SAMPLES_ON_EVALUATED_SUBSCRIBER,
        _evaluation(EVENT_EVALUATED, EVENT_EVALUATED_VERSION, event_id, [came, uuid4()]),
    )

    assert await _samples(maker, event_id) == {
        came: (True, True),
        missed: (False, True),
        left_after: (False, True),
    }
    async with maker() as session:
        requested = await session.scalars(
            select(OutboxEventModel.payload).where(
                OutboxEventModel.name == f"job:{RECALCULATE_RELIABILITY_JOB_NAME}",
                OutboxEventModel.payload["user_id"].astext.in_(
                    [str(came), str(missed), str(left_after)]
                ),
            )
        )
        assert len(list(requested)) == 3

    await _deliver(
        maker,
        SAMPLES_ON_CORRECTED_SUBSCRIBER,
        _evaluation(
            RECORDING_CORRECTED,
            RECORDING_CORRECTED_VERSION,
            event_id,
            [],
            recording_status="not_recorded",
        ),
    )

    assert await _samples(maker, event_id) == {
        came: (False, False),
        missed: (False, False),
        left_after: (False, False),
    }


@_async_test
async def test_recalculation_reports_below_threshold_then_recovery_and_the_reader_scores(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    user_id = await seed_active_user(maker)
    await _seed_samples(maker, user_id, [True, False, False, False, False], days=10)

    await _recalculate(maker, user_id)
    await _recalculate(maker, user_id)

    applied = await _decision_events(maker, user_id)
    assert [event.name for event in applied] == ["reports.automated_decision.applied"]
    assert applied[0].payload["metric_value"] == 20
    reader: Any
    async with maker() as session:
        reader = get_reliability_reader(session)
        own = await reader.get_own_reliability(user_id)
    assert (own.reliability_percent, own.counted_confirmations, own.attended) == (20, 5, 1)
    assert own.restriction is None  # the projection follows reports' event (story 10)

    decision_id = UUID(str(applied[0].payload["automated_decision_id"]))
    restriction_id = uuid4()
    async with maker() as session:
        session.add(
            ReliabilityRestrictionModel(
                id=restriction_id,
                user_id=user_id,
                source="automated",
                decision_id=decision_id,
                reason_code="reliability_below_threshold",
                metric_percent=20,
                confirmations_count=5,
                applied_at=datetime.now(UTC),
            )
        )
        await session.commit()
    await _seed_samples(maker, user_id, [True] * 5, days=1)

    await _recalculate(maker, user_id)

    lifted = await _decision_events(maker, user_id)
    assert [event.name for event in lifted] == [
        "reports.automated_decision.applied",
        "reports.automated_decision.lifted",
    ]
    assert lifted[1].payload["lift_reason"] == "metric_recovered"
    async with maker() as session:
        reader = get_reliability_reader(session)
        own = await reader.get_own_reliability(user_id)
        info = await reader.get_restriction(restriction_id)
    assert (own.reliability_percent, own.counted_confirmations, own.attended) == (60, 10, 6)
    assert own.restriction is not None and own.restriction.restriction_id == restriction_id
    assert info is not None and info.active and info.source == "automated"
