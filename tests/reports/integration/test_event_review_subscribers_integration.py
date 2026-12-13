"""The five subscribers of events events with the real worker (reports story 10-12; BRQ-04 S4,
S5 steps 3-4, A13, A16; BRQ-13 R1, R3, AC4; BRQ-11 R7). Events is the producer: the platform test
helper emits its events."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    AutomatedDecisionModel,
    ModerationActionModel,
    ReportCaseModel,
)
from tests.integration_helpers import run_db_operation, seed_active_user
from tests.outbox_harness import OutboxHarness
from tests.reports.integration.reports_support import seed_case

pytestmark = pytest.mark.integration


async def _emit(settings: Any, name: str, version: int, payload: dict[str, Any]) -> None:
    async with OutboxHarness(
        settings,
        events=build_event_registry(),
        subscribers=build_subscribers(),
        jobs=build_module_jobs(),
    ) as harness:
        await harness.emit(payload["event_id"], name=name, version=version, payload=payload)
        await harness.run_until_idle()
        assert await harness.count("outbox_dead_letters") == 0


def _emit_sync(settings: Any, name: str, version: int, payload: dict[str, Any]) -> None:
    asyncio.run(_emit(settings, name, version, payload))


def _review_cases(event_id: UUID) -> list[ReportCaseModel]:
    async def read(session: AsyncSession) -> list[ReportCaseModel]:
        rows = await session.execute(
            select(ReportCaseModel)
            .where(ReportCaseModel.kind == "event_review", ReportCaseModel.target_id == event_id)
            .order_by(ReportCaseModel.review_round)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _requested(event_id: UUID, organizer_id: UUID, *, review_round: int = 1) -> dict[str, Any]:
    now = datetime.now(UTC)
    return {
        "event_id": event_id,
        "organizer_id": organizer_id,
        "type": "public",
        "occurred_at": now,
        "title": "Board games night",
        "reasons": ["pilot"],
        "review_round": review_round,
        "is_resume": False,
        "requested_at": now,
        "target_due_at": now + timedelta(hours=2),
        "due_at": now + timedelta(hours=24),
        "always_review": False,
    }


def _published(event_id: UUID, organizer_id: UUID, **changes: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "event_id": event_id,
        "organizer_id": organizer_id,
        "type": "public",
        "occurred_at": now,
        "title": "Board games night",
        "category_id": uuid4(),
        "city_id": uuid4(),
        "start_at": now + timedelta(days=2),
        "end_at": now + timedelta(days=2, hours=3),
        "capacity": 10,
        "via": "auto_approved",
        "is_resume": False,
        "review_round": 1,
        "post_review_flagged": False,
        "published_at": now,
    }
    payload.update(changes)
    return payload


def test_a_review_request_opens_one_case_per_round_with_the_deadlines_of_events(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    organizer = asyncio.run(seed_active_user(integration_session_maker))
    event_id = uuid4()
    payload = _requested(event_id, organizer)

    _emit_sync(integration_settings, "events.event.review_requested", 2, payload)
    _emit_sync(integration_settings, "events.event.review_requested", 2, payload)
    _emit_sync(
        integration_settings,
        "events.event.review_requested",
        2,
        _requested(event_id, organizer, review_round=2),
    )

    first, second = _review_cases(event_id)
    assert (first.review_round, second.review_round) == (1, 2)
    assert (first.kind, first.source, first.category, first.status) == (
        "event_review",
        "system",
        None,
        "received",
    )
    assert first.reporter_user_id is None and first.target_owner_user_id == organizer
    assert first.due_at - first.created_at == pytest.approx(
        timedelta(hours=24), abs=timedelta(seconds=5)
    )
    assert first.target_due_at - first.created_at < timedelta(hours=3)


def test_auto_approval_closes_the_case_unless_the_event_was_flagged_after_publishing(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    organizer = asyncio.run(seed_active_user(integration_session_maker))
    plain, flagged = uuid4(), uuid4()
    for event_id in (plain, flagged):
        _emit_sync(
            integration_settings,
            "events.event.review_requested",
            2,
            _requested(event_id, organizer),
        )

    _emit_sync(integration_settings, "events.event.published", 2, _published(plain, organizer))
    _emit_sync(
        integration_settings,
        "events.event.published",
        2,
        _published(flagged, organizer, post_review_flagged=True),
    )
    # A review the moderator approved is closed by the moderator's flow, not here.
    other = uuid4()
    _emit_sync(
        integration_settings, "events.event.review_requested", 2, _requested(other, organizer)
    )
    _emit_sync(
        integration_settings,
        "events.event.published",
        2,
        _published(other, organizer, via="review_approved"),
    )

    (closed,) = _review_cases(plain)
    assert (closed.status, closed.close_reason) == ("closed", "resolved_automatically")
    assert closed.retention_until is not None
    assert _review_cases(flagged)[0].status == "received"
    assert _review_cases(other)[0].status == "received"


def test_unpublishing_an_event_under_review_closes_its_open_cases(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    organizer = asyncio.run(seed_active_user(integration_session_maker))
    event_id, kept = uuid4(), uuid4()
    for current in (event_id, kept):
        _emit_sync(
            integration_settings, "events.event.review_requested", 2, _requested(current, organizer)
        )

    def unpublished(target: UUID, previous: str) -> dict[str, Any]:
        now = datetime.now(UTC)
        return {
            "event_id": target,
            "organizer_id": organizer,
            "type": "public",
            "occurred_at": now,
            "previous_state": previous,
            "reason": "owner suspended",
            "actor_kind": "system",
            "by_account_status": True,
            "case_id": None,
            "action_id": None,
            "joined_user_ids": [],
            "waitlisted_user_ids": [],
            "unpublished_at": now,
        }

    _emit_sync(
        integration_settings, "events.event.unpublished", 2, unpublished(event_id, "under_review")
    )
    _emit_sync(integration_settings, "events.event.unpublished", 2, unpublished(kept, "published"))

    assert _review_cases(event_id)[0].status == "closed"
    assert _review_cases(kept)[0].status == "received"


def test_a_stop_word_hide_records_the_decision_and_opens_a_review_case_once(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    organizer = asyncio.run(seed_active_user(integration_session_maker))
    event_id = uuid4()
    now = datetime.now(UTC)
    payload = {
        "event_id": event_id,
        "organizer_id": organizer,
        "type": "public",
        "occurred_at": now,
        "reason_kind": "stop_word_match",
        "reason": "stop word",
        "case_id": None,
        "action_id": None,
        "matched_stop_word_ids": [uuid4()],
        "joined_user_ids": [],
        "waitlisted_user_ids": [],
        "hidden_at": now,
    }

    _emit_sync(integration_settings, "events.event.hidden", 2, payload)
    _emit_sync(integration_settings, "events.event.hidden", 2, {**payload, "occurred_at": now})
    moderator = {**payload, "event_id": uuid4(), "reason_kind": "moderator"}
    _emit_sync(integration_settings, "events.event.hidden", 2, moderator)

    async def read(session: AsyncSession) -> list[AutomatedDecisionModel]:
        rows = await session.execute(
            select(AutomatedDecisionModel).where(AutomatedDecisionModel.user_id == organizer)
        )
        return list(rows.scalars())

    (decision,) = run_db_operation(read)
    assert (decision.decision_type, decision.subject_id, decision.status) == (
        "event_auto_hide",
        event_id,
        "applied",
    )
    assert decision.subject_snapshot_id is not None and decision.source_module == "events"
    assert len(_review_cases(event_id)) == 1
    assert _review_cases(moderator["event_id"]) == []


@pytest.mark.parametrize(
    ("expected_state", "reason", "rejection_reason", "status"),
    [
        ("under_review", "state_changed", "state_changed", "received"),
        # Another decision got there first: the event already has the result.
        ("under_review", "already_applied", "already_applied", "decided"),
        # "Keep published" after publication: nothing to apply, the decision stands (B-03).
        ("published", "already_applied", None, "decided"),
    ],
)
def test_a_rejected_approval_reopens_the_case_only_when_the_event_lacks_the_result(
    integration_settings: Any,
    integration_session_maker: Any,
    expected_state: str,
    reason: str,
    rejection_reason: str | None,
    status: str,
) -> None:
    organizer = asyncio.run(seed_active_user(integration_session_maker))
    event_id = uuid4()
    case_id = seed_case(
        reporter_user_id=organizer,
        kind="event_review",
        category=None,
        source="system",
        status="decided",
        decided_at=datetime.now(UTC),
        target_type="event",
        target_id=event_id,
        review_round=1,
    )

    async def seed_action(session: AsyncSession) -> UUID:
        action_id = uuid4()
        session.add(
            ModerationActionModel(
                id=action_id,
                case_id=case_id,
                actor_kind="staff",
                actor_staff_id=uuid4(),
                action_type="approve_event",
                expected_target_state=expected_state,
                target_type="event",
                target_id=event_id,
                subject_user_id=organizer,
                starts_at=datetime.now(UTC),
            )
        )
        await session.commit()
        return action_id

    action_id = run_db_operation(seed_action)
    now = datetime.now(UTC)

    _emit_sync(
        integration_settings,
        "events.moderation_action.rejected",
        1,
        {
            "event_id": event_id,
            "organizer_id": organizer,
            "type": "public",
            "occurred_at": now,
            "action_id": action_id,
            "action_type": "approve_event",
            "expected_state": expected_state,
            "current_state": "published",
            "reason": reason,
            "rejected_at": now,
        },
    )

    async def read(session: AsyncSession) -> tuple[ModerationActionModel, ReportCaseModel]:
        action = (
            await session.execute(
                select(ModerationActionModel).where(ModerationActionModel.id == action_id)
            )
        ).scalar_one()
        case = (
            await session.execute(select(ReportCaseModel).where(ReportCaseModel.id == case_id))
        ).scalar_one()
        return action, case

    action, case = run_db_operation(read)
    assert action.rejection_reason == rejection_reason
    assert (action.rejected_at is None) == (rejection_reason is None)
    assert case.status == status
    assert (case.decided_at is None) == (status == "received")
