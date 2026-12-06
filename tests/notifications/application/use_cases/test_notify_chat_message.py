import asyncio
from uuid import UUID, uuid4

from app.modules.notifications.application.use_cases.notify_chat_message import (
    NotifyChatMessageUseCase,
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

EVENT_ID, CHAT_ID, AUTHOR = uuid4(), uuid4(), uuid4()
OFFLINE_A, OFFLINE_B = uuid4(), uuid4()


def _run(
    *,
    notifications: Notifications,
    outbox: Outbox,
    recipients: list[UUID] | None = None,
    preview: str = "See you at seven",
    events: Events | None = None,
    **writer_options: object,
):
    audience = [OFFLINE_A, OFFLINE_B] if recipients is None else recipients
    use_case = NotifyChatMessageUseCase(
        creation(
            users=[*audience, AUTHOR], notifications=notifications, outbox=outbox, **writer_options
        ),
        events_reader(events if events is not None else Events({EVENT_ID: event_facts(EVENT_ID)})),
    )
    return asyncio.run(
        use_case.execute(
            source_outbox_id=uuid4(),
            chat_id=CHAT_ID,
            event_id=EVENT_ID,
            author_id=AUTHOR,
            preview=preview,
            offline_recipient_ids=audience,
        )
    )


def test_each_offline_recipient_gets_n9_out_of_the_badge_and_without_the_author() -> None:
    notifications, outbox = Notifications(), Outbox()

    created = _run(notifications=notifications, outbox=outbox)

    assert len(created) == 2
    for user_id in (OFFLINE_A, OFFLINE_B):
        [row] = notifications.of_user(user_id)
        assert row.type is NotificationType.CHAT_MESSAGE
        assert row.params == {"event_title": "Board games", "preview": "See you at seven"}
        assert row.target.type is NotificationTargetType.CHAT
        assert (row.target.chat_id, row.target.event_id) == (CHAT_ID, EVENT_ID)
        assert row.counts_in_badge is False
        assert str(AUTHOR) not in repr(row)
    assert notifications.of_user(AUTHOR) == []
    assert len(outbox.jobs) == 2


def test_the_preview_is_cut_to_sixty_characters() -> None:
    notifications, outbox = Notifications(), Outbox()

    _run(notifications=notifications, outbox=outbox, recipients=[OFFLINE_A], preview="x" * 200)

    [row] = notifications.of_user(OFFLINE_A)
    assert len(str(row.params["preview"])) == 60


def test_an_empty_preview_is_left_out_of_the_params() -> None:
    notifications, outbox = Notifications(), Outbox()

    _run(notifications=notifications, outbox=outbox, recipients=[OFFLINE_A], preview="  ")

    [row] = notifications.of_user(OFFLINE_A)
    assert row.params == {"event_title": "Board games"}


def test_n9_is_held_at_night() -> None:
    notifications, outbox = Notifications(), Outbox()

    _run(notifications=notifications, outbox=outbox, now=NIGHT)

    assert {row.delivery_status for row in notifications.rows.values()} == {DeliveryStatus.HELD}
    assert outbox.jobs == []


def test_recipients_with_n9_off_or_who_blocked_the_author_get_nothing() -> None:
    notifications, outbox = Notifications(), Outbox()

    _run(
        notifications=notifications,
        outbox=outbox,
        disabled={NotificationType.CHAT_MESSAGE: {OFFLINE_A}},
        blocked={(OFFLINE_B, AUTHOR)},
    )

    assert notifications.rows == {} and outbox.jobs == []


def test_a_blocker_of_the_author_is_skipped_but_the_others_are_kept() -> None:
    notifications, outbox = Notifications(), Outbox()

    _run(notifications=notifications, outbox=outbox, blocked={(OFFLINE_B, AUTHOR)})

    assert [row.user_id for row in notifications.rows.values()] == [OFFLINE_A]


def test_no_offline_recipient_creates_nothing_and_reads_no_event() -> None:
    notifications, outbox = Notifications(), Outbox()

    assert _run(notifications=notifications, outbox=outbox, recipients=[]) == []
    assert notifications.rows == {}


def test_the_author_is_never_notified_even_when_listed() -> None:
    notifications, outbox = Notifications(), Outbox()

    _run(notifications=notifications, outbox=outbox, recipients=[OFFLINE_A, AUTHOR])

    assert notifications.of_user(AUTHOR) == []
    assert len(notifications.of_user(OFFLINE_A)) == 1


def test_a_gone_event_creates_nothing() -> None:
    notifications, outbox = Notifications(), Outbox()

    assert _run(notifications=notifications, outbox=outbox, events=Events()) == []
    assert notifications.rows == {}
