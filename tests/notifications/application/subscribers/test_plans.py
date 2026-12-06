import asyncio
from uuid import uuid4

from app.modules.notifications.application.subscribers.plans import build_plans_subscribers
from app.modules.notifications.domain.enums import NotificationType
from tests.notifications.application.subscribers._reaction_harness import (
    SESSION,
    Harness,
    envelope,
)
from tests.notifications.application.use_cases._reaction_doubles import Events, event_facts


def _event(user_id, event_id, kind):
    return envelope(
        "plans.reminder.due",
        1,
        {
            "reminder_id": str(uuid4()),
            "user_id": str(user_id),
            "event_id": str(event_id),
            "kind": kind,
            "fire_at": "2026-12-07T07:00:00+00:00",
        },
    )


def test_one_subscriber_with_a_stable_name() -> None:
    [subscriber] = build_plans_subscribers(Harness([], Events()).deps)

    assert (subscriber.name, subscriber.event_name, subscriber.event_version) == (
        "notifications.notify_plan_reminder",
        "plans.reminder.due",
        1,
    )


def test_each_kind_maps_to_its_type() -> None:
    user, event_id = uuid4(), uuid4()
    harness = Harness([user], Events({event_id: event_facts(event_id)}))
    [subscriber] = build_plans_subscribers(harness.deps)

    asyncio.run(subscriber.handle(_event(user, event_id, "r24"), SESSION))
    asyncio.run(subscriber.handle(_event(user, event_id, "r2"), SESSION))

    assert sorted(row.type for row in harness.notifications.rows.values()) == sorted(
        [NotificationType.REMINDER_24H, NotificationType.REMINDER_2H]
    )
