import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

from app.modules.notifications.application.dto import ErasedUserData
from app.modules.notifications.application.use_cases.erase_user_notifications import (
    EraseUserNotificationsUseCase,
)
from app.modules.notifications.domain.entities import NewNotification, NotificationTarget
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
)
from tests.notifications.application.use_cases._account_doubles import (
    NOW,
    Pipeline,
    Settings,
    Tokens,
)


def _row(user_id: UUID) -> NewNotification:
    return NewNotification(
        id=uuid4(),
        user_id=user_id,
        type=NotificationType.WAITLIST_PROMOTED,
        variant=None,
        params={},
        event_id=None,
        event_title=None,
        target=NotificationTarget(type=NotificationTargetType.NONE),
        source_outbox_id=uuid4(),
        merge_key=None,
        merge_window_ends_at=None,
        counts_in_badge=True,
        delivery_status=DeliveryStatus.DELIVERED,
        held_until=None,
        created_at=NOW,
        expires_at=NOW + timedelta(days=30),
    )


def _pipeline(user: UUID, other: UUID) -> Pipeline:
    pipeline = Pipeline(
        tokens=Tokens({uuid4(): user, uuid4(): user, uuid4(): other}),
        settings=Settings({user: 2, other: 1}),
    )
    for row in (_row(user), _row(user), _row(other)):
        pipeline.notifications.rows[row.id] = row
    pipeline.notifications.schedules = {uuid4(): user, uuid4(): other}
    return pipeline


def _run(pipeline: Pipeline, user: UUID, *, with_check_off_schedules: bool) -> ErasedUserData:
    return asyncio.run(
        EraseUserNotificationsUseCase(
            pipeline.push_tokens(),
            pipeline.creation()[1],
            pipeline.creation()[0],
        ).execute(user, with_check_off_schedules=with_check_off_schedules)
    )


def test_an_erasure_removes_every_row_of_the_user_and_nothing_of_others() -> None:
    user, other = uuid4(), uuid4()
    pipeline = _pipeline(user, other)

    erased = _run(pipeline, user, with_check_off_schedules=True)

    assert erased == ErasedUserData(
        push_tokens=2, settings=2, notifications=2, check_off_schedules=1
    )
    assert set(pipeline.tokens.sessions.values()) == {other}
    assert pipeline.settings.switches == {other: 1}
    assert {row.user_id for row in pipeline.notifications.rows.values()} == {other}
    assert set(pipeline.notifications.schedules.values()) == {other}


def test_a_merge_keeps_the_schedules() -> None:
    user, other = uuid4(), uuid4()
    pipeline = _pipeline(user, other)

    erased = _run(pipeline, user, with_check_off_schedules=False)

    assert erased.check_off_schedules == 0
    assert user in pipeline.notifications.schedules.values()
    assert erased.notifications == 2


def test_a_repeated_erasure_removes_nothing_more() -> None:
    user, other = uuid4(), uuid4()
    pipeline = _pipeline(user, other)
    _run(pipeline, user, with_check_off_schedules=True)

    assert _run(pipeline, user, with_check_off_schedules=True) == ErasedUserData(0, 0, 0, 0)
