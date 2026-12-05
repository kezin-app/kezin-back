"""Reminder scheduling and fire-time rules (stories 18-5, 18-6; BRQ-08 R3, A5, A6, AC7;
D-PLN-41, D-PLN-42; AD-16)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.modules.plans.domain.enums import ReminderKind, ReminderStatus
from app.modules.plans.domain.events import SEND_REMINDER_JOB_NAME, send_reminder_request
from app.modules.plans.domain.rules.reminders import (
    FireCheck,
    ReminderChange,
    ReminderPlan,
    check_event_fire,
    fire_at_for,
    is_schedulable,
    plan_reminders,
)
from tests.plans.fakes import NOW, make_reminder

START = NOW + timedelta(days=2)


def _changes(plans: tuple[ReminderPlan, ...]) -> dict[ReminderKind, ReminderChange]:
    return {plan.kind: plan.change for plan in plans}


def test_fire_at_is_the_start_minus_24_or_2_hours() -> None:
    assert fire_at_for(ReminderKind.R24, START) == START - timedelta(hours=24)
    assert fire_at_for(ReminderKind.R2, START) == START - timedelta(hours=2)


def test_only_a_time_still_ahead_is_schedulable() -> None:
    assert is_schedulable(NOW + timedelta(seconds=1), NOW)
    assert not is_schedulable(NOW, NOW)
    assert not is_schedulable(NOW - timedelta(seconds=1), NOW)


def test_no_rows_creates_both_kinds_at_their_offsets() -> None:
    plans = plan_reminders([], START, NOW)

    assert _changes(plans) == {
        ReminderKind.R24: ReminderChange.CREATE,
        ReminderKind.R2: ReminderChange.CREATE,
    }
    assert {plan.kind: plan.fire_at for plan in plans} == {
        ReminderKind.R24: START - timedelta(hours=24),
        ReminderKind.R2: START - timedelta(hours=2),
    }
    assert all(plan.reminder is None for plan in plans)


def test_a_join_less_than_24_hours_before_the_start_gets_no_r24() -> None:
    start = NOW + timedelta(hours=10)

    assert _changes(plan_reminders([], start, NOW)) == {
        ReminderKind.R24: ReminderChange.NONE,
        ReminderKind.R2: ReminderChange.CREATE,
    }
    assert _changes(plan_reminders([], NOW + timedelta(hours=2), NOW)) == {
        ReminderKind.R24: ReminderChange.NONE,
        ReminderKind.R2: ReminderChange.NONE,
    }


def test_scheduled_rows_are_kept_moved_or_cancelled_by_the_current_start() -> None:
    r24 = make_reminder(kind=ReminderKind.R24, fire_at=START - timedelta(hours=24))
    r2 = make_reminder(kind=ReminderKind.R2, fire_at=START - timedelta(hours=2))

    kept = plan_reminders([r24, r2], START, NOW)
    assert _changes(kept) == {
        ReminderKind.R24: ReminderChange.KEEP,
        ReminderKind.R2: ReminderChange.KEEP,
    }
    assert {plan.reminder for plan in kept} == {r24, r2}

    moved = START + timedelta(hours=2)
    assert _changes(plan_reminders([r24, r2], moved, NOW)) == {
        ReminderKind.R24: ReminderChange.RESCHEDULE,
        ReminderKind.R2: ReminderChange.RESCHEDULE,
    }

    earlier = NOW + timedelta(hours=5)
    assert _changes(plan_reminders([r24, r2], earlier, NOW)) == {
        ReminderKind.R24: ReminderChange.CANCEL,
        ReminderKind.R2: ReminderChange.RESCHEDULE,
    }


def test_a_sent_kind_is_not_scheduled_again_but_a_cancelled_one_is() -> None:
    sent = make_reminder(kind=ReminderKind.R24, status=ReminderStatus.SENT)
    cancelled = make_reminder(kind=ReminderKind.R2, status=ReminderStatus.CANCELLED)

    assert _changes(plan_reminders([sent, cancelled], START, NOW)) == {
        ReminderKind.R24: ReminderChange.NONE,
        ReminderKind.R2: ReminderChange.CREATE,
    }


def test_the_send_request_is_scheduled_at_fire_at_with_a_lock_naming_the_time() -> None:
    reminder_id = uuid4()
    fire_at = datetime(2027, 3, 2, 18, 0, tzinfo=UTC)

    request = send_reminder_request(reminder_id, fire_at)

    assert request.job_name == SEND_REMINDER_JOB_NAME == "plans.send_reminder"
    assert request.schedule_at == fire_at
    assert request.args == {"reminder_id": reminder_id, "fire_at": fire_at}
    assert request.queueing_lock == f"plans.send_reminder:{reminder_id}:2027-03-02T18:00:00+00:00"


def test_one_instant_in_another_zone_gives_the_same_lock() -> None:
    reminder_id = uuid4()
    fire_at = datetime(2027, 3, 2, 18, 0, tzinfo=UTC)
    almaty = fire_at.astimezone(ZoneInfo("Asia/Almaty"))

    assert (
        send_reminder_request(reminder_id, almaty).queueing_lock
        == send_reminder_request(reminder_id, fire_at).queueing_lock
    )


# Story 18-6: the fire-time re-check (`plans.md` §7; AD-16).


def test_the_event_check_needs_a_published_event_at_the_same_start() -> None:
    fire_at = START - timedelta(hours=2)

    assert check_event_fire(ReminderKind.R2, fire_at, state="published", start_at=START) is (
        FireCheck.DUE
    )
    assert (
        check_event_fire(
            ReminderKind.R24, START - timedelta(hours=24), state="published", start_at=START
        )
        is FireCheck.DUE
    )
    assert (
        check_event_fire(
            ReminderKind.R2, fire_at, state="published", start_at=START + timedelta(minutes=1)
        )
        is FireCheck.START_CHANGED
    )
    for state in ("hidden", "under_review", "draft", "cancelled", "completed"):
        assert check_event_fire(ReminderKind.R2, fire_at, state=state, start_at=START) is (
            FireCheck.NOT_PUBLISHED
        )


def test_the_event_check_compares_instants_not_time_zones() -> None:
    almaty = (START - timedelta(hours=2)).astimezone(ZoneInfo("Asia/Almaty"))

    assert check_event_fire(ReminderKind.R2, almaty, state="published", start_at=START) is (
        FireCheck.DUE
    )
