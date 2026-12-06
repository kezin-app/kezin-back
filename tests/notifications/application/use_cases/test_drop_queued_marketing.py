import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from app.modules.notifications.application.use_cases.drop_queued_marketing import (
    DropQueuedMarketingUseCase,
)
from app.modules.notifications.domain.entities import NewNotification, NotificationTarget
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
)
from tests.notifications.application.use_cases._account_doubles import NOW, Pipeline


def _row(
    user_id: UUID, notification_type: NotificationType, status: DeliveryStatus
) -> NewNotification:
    return NewNotification(
        id=uuid4(),
        user_id=user_id,
        type=notification_type,
        variant=None,
        params={},
        event_id=None,
        event_title=None,
        target=NotificationTarget(type=NotificationTargetType.NONE),
        source_outbox_id=uuid4(),
        merge_key=None,
        merge_window_ends_at=None,
        counts_in_badge=True,
        delivery_status=status,
        held_until=None,
        created_at=NOW,
        expires_at=NOW + timedelta(days=30),
    )


def _seeded(user: UUID, other: UUID) -> tuple[Pipeline, set[UUID]]:
    pipeline = Pipeline()
    marketing = NotificationType.MARKETING_RECOMMENDATION
    kept = [
        _row(user, marketing, DeliveryStatus.DELIVERED),
        _row(user, marketing, DeliveryStatus.NOT_DELIVERED),
        _row(user, NotificationType.REMINDER_24H, DeliveryStatus.HELD),
        _row(other, marketing, DeliveryStatus.HELD),
    ]
    dropped = [
        _row(user, marketing, DeliveryStatus.HELD),
        _row(user, marketing, DeliveryStatus.PENDING),
        _row(user, marketing, DeliveryStatus.SENDING),
    ]
    for row in (*kept, *dropped):
        pipeline.notifications.rows[row.id] = row
    return pipeline, {row.id for row in kept}


def _run(pipeline: Pipeline, user: UUID, consent_type: str, granted: bool) -> int:
    return asyncio.run(
        DropQueuedMarketingUseCase(pipeline.creation()[0], pipeline.delivery_repository()).execute(
            user, consent_type, granted
        )
    )


def test_a_c5_withdrawal_drops_the_users_marketing_not_yet_pushed() -> None:
    user, other = uuid4(), uuid4()
    pipeline, kept = _seeded(user, other)

    assert _run(pipeline, user, "c5", False) == 3

    assert set(pipeline.notifications.rows) == kept
    assert pipeline.deliveries.abandoned == [
        (
            user,
            frozenset({NotificationType.MARKETING_RECOMMENDATION, NotificationType.MARKETING_NEWS}),
        )
    ]


@pytest.mark.parametrize(("consent_type", "granted"), [("c5", True), ("c1", False), ("c2", False)])
def test_other_consent_changes_drop_nothing(consent_type: str, granted: bool) -> None:
    user = uuid4()
    pipeline, _ = _seeded(user, uuid4())
    before = set(pipeline.notifications.rows)

    assert _run(pipeline, user, consent_type, granted) == 0
    assert set(pipeline.notifications.rows) == before
    assert pipeline.deliveries.abandoned == []
