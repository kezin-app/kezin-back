import asyncio
from uuid import uuid4

from app.modules.notifications.application.use_cases.mark_chat_notifications_read import (
    MarkChatNotificationsReadUseCase,
)
from app.modules.notifications.application.use_cases.notify_chat_message import (
    NotifyChatMessageUseCase,
)
from tests.notifications.application.use_cases._reaction_doubles import (
    NOON,
    Events,
    Notifications,
    Outbox,
    creation,
    event_facts,
    events_reader,
)

EVENT_ID, CHAT_ID, OTHER_CHAT_ID, AUTHOR, USER, OTHER_USER = (uuid4() for _ in range(6))


def _message(notifications: Notifications, chat_id, users) -> None:
    asyncio.run(
        NotifyChatMessageUseCase(
            creation(users=[*users, AUTHOR], notifications=notifications, outbox=Outbox()),
            events_reader(Events({EVENT_ID: event_facts(EVENT_ID)})),
        ).execute(
            source_outbox_id=uuid4(),
            chat_id=chat_id,
            event_id=EVENT_ID,
            author_id=AUTHOR,
            preview="hi",
            offline_recipient_ids=users,
        )
    )


def test_a_moved_marker_reads_only_that_users_n9_of_that_chat() -> None:
    notifications = Notifications()
    _message(notifications, CHAT_ID, [USER, OTHER_USER])
    _message(notifications, CHAT_ID, [USER])
    _message(notifications, OTHER_CHAT_ID, [USER])

    marked = asyncio.run(
        MarkChatNotificationsReadUseCase(notifications, lambda: NOON).execute(
            user_id=USER, chat_id=CHAT_ID
        )
    )

    assert marked == 2
    read_rows = [notifications.rows[notification_id] for notification_id in notifications.read]
    assert {(row.user_id, row.target.chat_id) for row in read_rows} == {(USER, CHAT_ID)}
    assert set(notifications.read.values()) == {NOON}


def test_a_repeated_marker_marks_nothing_more() -> None:
    notifications = Notifications()
    _message(notifications, CHAT_ID, [USER])
    use_case = MarkChatNotificationsReadUseCase(notifications, lambda: NOON)

    first = asyncio.run(use_case.execute(user_id=USER, chat_id=CHAT_ID))
    second = asyncio.run(use_case.execute(user_id=USER, chat_id=CHAT_ID))

    assert (first, second) == (1, 0)
