import asyncio
from uuid import uuid4

from app.modules.notifications.application.use_cases.notify_invitation import (
    NotifyInvitationUseCase,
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

EVENT_ID, SENDER, INVITEE = uuid4(), uuid4(), uuid4()


def _run(
    *,
    notifications: Notifications,
    outbox: Outbox,
    events: Events | None = None,
    **writer_options: object,
):
    use_case = NotifyInvitationUseCase(
        creation(
            users=[INVITEE, SENDER], notifications=notifications, outbox=outbox, **writer_options
        ),
        events_reader(events if events is not None else Events({EVENT_ID: event_facts(EVENT_ID)})),
    )
    return asyncio.run(
        use_case.execute(
            source_outbox_id=uuid4(), event_id=EVENT_ID, sender_id=SENDER, invitee_id=INVITEE
        )
    )


def test_the_invitee_gets_n12_with_the_event_title_and_no_sender() -> None:
    notifications, outbox = Notifications(), Outbox()

    [notification_id] = _run(notifications=notifications, outbox=outbox)

    [row] = notifications.of_user(INVITEE)
    assert row.id == notification_id
    assert row.type is NotificationType.EVENT_INVITATION
    assert row.variant is None
    assert row.params == {"event_title": "Board games"}
    assert row.target.type is NotificationTargetType.EVENT
    assert row.target.event_id == EVENT_ID
    assert (row.event_id, row.event_title) == (EVENT_ID, "Board games")
    assert row.counts_in_badge is True
    assert str(SENDER) not in repr(row)
    assert notifications.of_user(SENDER) == []
    assert len(outbox.jobs) == 1


def test_n12_is_held_at_night_and_not_dispatched() -> None:
    notifications, outbox = Notifications(), Outbox()

    _run(notifications=notifications, outbox=outbox, now=NIGHT)

    [row] = notifications.of_user(INVITEE)
    assert row.delivery_status is DeliveryStatus.HELD
    assert row.held_until is not None
    assert outbox.jobs == []


def test_an_invitee_who_blocked_the_sender_gets_nothing() -> None:
    notifications, outbox = Notifications(), Outbox()

    created = _run(notifications=notifications, outbox=outbox, blocked={(INVITEE, SENDER)})

    assert created == []
    assert notifications.rows == {} and outbox.jobs == []


def test_a_sender_blocked_by_the_invitee_does_not_matter_the_other_way_round() -> None:
    notifications, outbox = Notifications(), Outbox()

    created = _run(notifications=notifications, outbox=outbox, blocked={(SENDER, INVITEE)})

    assert len(created) == 1


def test_n12_switched_off_creates_nothing() -> None:
    notifications, outbox = Notifications(), Outbox()

    created = _run(
        notifications=notifications,
        outbox=outbox,
        disabled={NotificationType.EVENT_INVITATION: {INVITEE}},
    )

    assert created == [] and notifications.rows == {}


def test_an_erased_or_inactive_invitee_gets_nothing() -> None:
    for options in ({"erased": [INVITEE]}, {"statuses": {INVITEE: "suspended"}}):
        notifications, outbox = Notifications(), Outbox()

        assert _run(notifications=notifications, outbox=outbox, **options) == []
        assert notifications.rows == {}


def test_an_event_that_is_gone_creates_nothing() -> None:
    notifications, outbox = Notifications(), Outbox()

    assert _run(notifications=notifications, outbox=outbox, events=Events()) == []
    assert notifications.rows == {} and outbox.jobs == []


def test_a_private_event_invitation_carries_only_the_title() -> None:
    notifications, outbox = Notifications(), Outbox()
    events = Events({EVENT_ID: event_facts(EVENT_ID, kind="private")})

    _run(notifications=notifications, outbox=outbox, events=events)

    [row] = notifications.of_user(INVITEE)
    assert row.params == {"event_title": "Board games"}
