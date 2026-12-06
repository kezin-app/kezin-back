import asyncio
from datetime import UTC, datetime
from uuid import uuid4

from app.modules.notifications.application.use_cases.notify_plan_reminder import (
    NotifyPlanReminderUseCase,
)
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
)
from tests.notifications.application.use_cases._reaction_doubles import (
    NIGHT,
    Events,
    Notifications,
    Outbox,
    creation,
    event_facts,
    events_reader,
)

EVENT_ID, USER = uuid4(), uuid4()
START = datetime(2026, 12, 8, 13, 0, tzinfo=UTC)


def _run(
    kind: str,
    *,
    notifications: Notifications,
    outbox: Outbox,
    events: Events | None = None,
    **writer_options: object,
):
    use_case = NotifyPlanReminderUseCase(
        creation(users=[USER], notifications=notifications, outbox=outbox, **writer_options),
        events_reader(events if events is not None else Events({EVENT_ID: event_facts(EVENT_ID)})),
    )
    return asyncio.run(
        use_case.execute(source_outbox_id=uuid4(), user_id=USER, event_id=EVENT_ID, kind=kind)
    )


def test_r24_creates_n6_with_title_and_start_and_no_place() -> None:
    notifications, outbox = Notifications(), Outbox()

    [notification_id] = _run("r24", notifications=notifications, outbox=outbox)

    [row] = notifications.of_user(USER)
    assert row.id == notification_id
    assert row.type is NotificationType.REMINDER_24H
    assert row.params == {"event_title": "Board games", "start_at": START.isoformat()}
    assert row.target.type is NotificationTargetType.EVENT and row.target.event_id == EVENT_ID
    assert row.counts_in_badge is True
    assert len(outbox.jobs) == 1


def test_r2_for_a_public_event_carries_the_time_the_place_and_the_meeting_point() -> None:
    notifications, outbox = Notifications(), Outbox()

    _run("r2", notifications=notifications, outbox=outbox)

    [row] = notifications.of_user(USER)
    assert row.type is NotificationType.REMINDER_2H
    assert row.params == {
        "event_title": "Board games",
        "start_at": START.isoformat(),
        "place_name": "Cafe Ular",
        "meeting_point": "By the red door",
    }


def test_r2_for_a_private_event_never_carries_a_place_or_an_address() -> None:
    notifications, outbox = Notifications(), Outbox()
    events = Events({EVENT_ID: event_facts(EVENT_ID, kind="private")})

    _run("r2", notifications=notifications, outbox=outbox, events=events)

    [row] = notifications.of_user(USER)
    assert row.params == {"event_title": "Board games", "start_at": START.isoformat()}
    assert "Abay" not in repr(row)


def test_reminders_are_delivered_at_night_not_held() -> None:
    for kind in ("r24", "r2"):
        notifications, outbox = Notifications(), Outbox()

        _run(kind, notifications=notifications, outbox=outbox, now=NIGHT)

        [row] = notifications.of_user(USER)
        assert row.delivery_status is DeliveryStatus.PENDING
        assert len(outbox.jobs) == 1


def test_a_switched_off_reminder_creates_nothing() -> None:
    notifications, outbox = Notifications(), Outbox()

    created = _run(
        "r2",
        notifications=notifications,
        outbox=outbox,
        disabled={NotificationType.REMINDER_2H: {USER}},
    )
    other = _run(
        "r24",
        notifications=notifications,
        outbox=outbox,
        disabled={NotificationType.REMINDER_2H: {USER}},
    )

    assert created == []
    assert len(other) == 1  # N6 and N7 are switched separately


def test_an_unknown_kind_or_a_gone_event_creates_nothing() -> None:
    notifications, outbox = Notifications(), Outbox()

    assert _run("r48", notifications=notifications, outbox=outbox) == []
    assert _run("r24", notifications=notifications, outbox=outbox, events=Events()) == []
    assert notifications.rows == {} and outbox.jobs == []
