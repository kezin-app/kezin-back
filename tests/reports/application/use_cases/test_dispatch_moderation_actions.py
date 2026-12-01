import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.modules.reports.application.operations.create_moderation_action_operation import (
    CreateActionCommand,
    create_moderation_action,
)
from app.modules.reports.application.use_cases.dispatch_moderation_actions import (
    DispatchModerationActionsUseCase,
)
from app.modules.reports.domain.enums import ActionType, ActorKind, Severity, TargetType
from tests.reports.application.fakes import FakeActions, FakeOutbox, FakeSession

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
CASE = uuid4()
USER = uuid4()


def _create(actions: FakeActions, **changes: object):
    values: dict[str, object] = {
        "action_type": ActionType.SUSPEND,
        "actor_kind": ActorKind.STAFF,
        "actor_staff_id": uuid4(),
        "target_type": TargetType.USER,
        "target_id": USER,
        "subject_user_id": USER,
        "case_id": CASE,
        "duration_days": 7,
        "rule_code": "P19",
        "reason": "Facts.",
        "severity": Severity.S2,
    }
    values.update(changes)
    return asyncio.run(
        create_moderation_action(
            CreateActionCommand(**values),  # type: ignore[arg-type]
            actions=actions,  # type: ignore[arg-type]
            outbox=FakeOutbox(),
            now=T0,
        )
    ).action


def _dispatch(actions: FakeActions, now: datetime, outbox: FakeOutbox | None = None):
    outbox = outbox or FakeOutbox()
    result = asyncio.run(
        DispatchModerationActionsUseCase(
            actions,  # type: ignore[arg-type]
            outbox,  # type: ignore[arg-type]
            FakeSession(),  # type: ignore[arg-type]
            clock=lambda: now,
        ).execute()
    )
    return result, outbox


def test_a_scheduled_ban_emits_applied_once_when_it_starts() -> None:
    actions = FakeActions(cases={CASE})
    ban = _create(actions, action_type=ActionType.BAN, duration_days=None)

    early, early_outbox = _dispatch(actions, T0 + timedelta(hours=23))
    # The fake lists every unemitted row; the use case re-checks the time at fire time.
    result, outbox = _dispatch(actions, T0 + timedelta(hours=24))
    again, again_outbox = _dispatch(actions, T0 + timedelta(hours=25))

    assert early.started == 0 and early_outbox.events == []
    assert result.started == 1 and outbox.names() == ["reports.moderation_action.applied"]
    assert outbox.events[0].payload["action_id"] == ban.id
    assert again.started == 0 and again_outbox.events == []


def test_a_suspension_that_reached_its_end_emits_ended_with_lift_reason_expired_once() -> None:
    actions = FakeActions(cases={CASE})
    suspension = _create(actions)

    before, _ = _dispatch(actions, T0 + timedelta(days=6))
    result, outbox = _dispatch(actions, T0 + timedelta(days=7))
    again, again_outbox = _dispatch(actions, T0 + timedelta(days=8))

    assert before.ended == 0 and result.ended == 1 and again.ended == 0
    (event,) = outbox.events
    assert event.name == "reports.moderation_action.ended" and event.version == 2
    assert event.payload["action_id"] == suspension.id
    assert event.payload["lift_reason"] == "expired" and event.payload[
        "ended_at"
    ] == T0 + timedelta(days=7)
    assert again_outbox.events == []


def test_a_reverted_action_is_never_ended_or_started() -> None:
    actions = FakeActions(cases={CASE})
    ban = _create(actions, action_type=ActionType.BAN, duration_days=None)
    suspension = _create(actions)
    for original in (ban, suspension):
        _create(
            actions,
            action_type=ActionType.RESTORE,
            target_type=None,
            target_id=None,
            subject_user_id=None,
            duration_days=None,
            rule_code=None,
            reason=None,
            reverts_action_id=original.id,
        )

    result, outbox = _dispatch(actions, T0 + timedelta(days=30))

    assert (result.started, result.ended) == (0, 0) and outbox.events == []


def test_an_undecided_age_check_expires_and_emits_the_event_once() -> None:
    actions = FakeActions(cases={CASE})
    minor = _create(actions, duration_days=None, is_suspected_minor=True, severity=Severity.S1)

    before, _ = _dispatch(actions, T0 + timedelta(days=6))
    result, outbox = _dispatch(actions, T0 + timedelta(days=7))
    again, again_outbox = _dispatch(actions, T0 + timedelta(days=8))

    assert before.age_checks_expired == 0 and again.age_checks_expired == 0
    assert result.age_checks_expired == 1 and result.ended == 0
    (event,) = outbox.events
    assert event.name == "reports.age_check.expired"
    assert event.payload["action_id"] == minor.id and event.payload["user_id"] == USER
    assert actions.rows[minor.id].age_check_outcome == "expired"
    assert again_outbox.events == []


def test_a_failing_action_does_not_stop_the_others() -> None:
    actions = FakeActions(cases={CASE})
    bad = _create(actions)
    good = _create(actions, target_id=uuid4(), subject_user_id=uuid4())
    actions.failing.add(bad.id)

    result, outbox = _dispatch(actions, T0 + timedelta(days=8))

    assert result.ended == 1 and result.failed == 1
    assert [e.payload["action_id"] for e in outbox.events] == [good.id]
