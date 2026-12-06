from datetime import datetime
from typing import Any
from uuid import uuid4

from app.core.dependencies import build_event_registry
from app.modules.notifications.application.subscribers.joins import build_joins_subscribers
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)
from app.modules.notifications.domain.enums import NotificationType as T
from app.modules.notifications.domain.rules.quiet_hours import ALMATY
from tests.notifications.application.subscribers._reaction_doubles import (
    Accounts,
    Events,
    Settings,
    World,
    facts,
)

EVENT_ID = uuid4()
ORGANIZER = uuid4()
REQUESTER = uuid4()
REQUEST_ID = uuid4()
NIGHT = datetime(2026, 12, 5, 23, 30, tzinfo=ALMATY)


def _world(event_type: Any = "public", **parts: Any) -> World:
    return World(
        events=Events(facts(EVENT_ID, organizer_id=ORGANIZER, event_type=event_type)), **parts
    )


def _created() -> dict[str, Any]:
    return {
        "request_id": str(REQUEST_ID),
        "event_id": str(EVENT_ID),
        "event_title": "Board games",
        "requester_id": str(REQUESTER),
        "organizer_id": str(ORGANIZER),
        "created_at": "2026-12-05T07:00:00+00:00",
    }


def _decided(**changes: Any) -> dict[str, Any]:
    return {
        "request_id": str(REQUEST_ID),
        "event_id": str(EVENT_ID),
        "requester_id": str(REQUESTER),
        "decided_at": "2026-12-05T07:00:00+00:00",
        **changes,
    }


def test_every_subscriber_names_an_event_version_the_producers_declare() -> None:
    registry = build_event_registry()
    subscribers = build_joins_subscribers(World().deps())

    assert len({item.name for item in subscribers}) == len(subscribers) == 6
    for subscriber in subscribers:
        assert registry.has(subscriber.event_name, subscriber.event_version), subscriber.name


def test_a_join_request_tells_the_organizer_and_opens_the_event_requests() -> None:
    world = _world()
    subscribers = build_joins_subscribers(world.deps())

    outbox_id = world.deliver(subscribers, "notifications.notify_join_request_created", _created())

    [row] = world.notifications.of(ORGANIZER)
    stored = row.notification
    assert stored.type is NotificationType.JOIN_REQUEST_RECEIVED
    assert stored.params == {"event_title": "Board games"}
    assert stored.target.type is NotificationTargetType.EVENT_REQUESTS
    assert stored.target.event_id == EVENT_ID
    assert stored.source_outbox_id == outbox_id
    assert stored.delivery_status is DeliveryStatus.PENDING
    assert world.notifications.of(REQUESTER) == []


def test_a_join_request_at_night_is_held_until_eight() -> None:
    world = _world()
    world.now = NIGHT
    subscribers = build_joins_subscribers(world.deps())

    world.deliver(subscribers, "notifications.notify_join_request_created", _created())

    [row] = world.notifications.of(ORGANIZER)
    assert row.notification.delivery_status is DeliveryStatus.HELD
    assert row.notification.held_until == datetime(2026, 12, 6, 8, 0, tzinfo=ALMATY)
    assert world.outbox.jobs == []


def test_an_organizer_who_switched_n1_off_gets_nothing() -> None:
    world = _world(settings=Settings({T.JOIN_REQUEST_RECEIVED: {ORGANIZER}}))
    subscribers = build_joins_subscribers(world.deps())

    world.deliver(subscribers, "notifications.notify_join_request_created", _created())

    assert world.notifications.rows == {}


def test_an_approval_and_a_decline_tell_the_requester_and_open_the_request() -> None:
    world = _world()
    subscribers = build_joins_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_join_request_approved",
        _decided(participation_id=str(uuid4()), waitlist_entry_id=None, outcome="going"),
    )
    world.deliver(subscribers, "notifications.notify_join_request_declined", _decided())

    rows = world.notifications.of(REQUESTER)
    assert {row.notification.variant for row in rows} == {
        NotificationVariant.APPROVED,
        NotificationVariant.DECLINED,
    }
    for row in rows:
        stored = row.notification
        assert stored.type is NotificationType.JOIN_REQUEST_DECIDED
        assert stored.params == {"event_title": "Board games"}
        assert stored.target.type is NotificationTargetType.REQUEST
        assert stored.target.request_id == REQUEST_ID
        assert stored.delivery_status is DeliveryStatus.PENDING


def test_a_request_approved_while_full_is_still_an_approval() -> None:
    world = _world()
    subscribers = build_joins_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_join_request_approved",
        _decided(participation_id=None, waitlist_entry_id=str(uuid4()), outcome="waitlisted"),
    )

    [row] = world.notifications.of(REQUESTER)
    assert row.notification.variant is NotificationVariant.APPROVED


def test_a_requester_who_switched_n2_off_gets_nothing() -> None:
    world = _world(settings=Settings({T.JOIN_REQUEST_DECIDED: {REQUESTER}}))
    subscribers = build_joins_subscribers(world.deps())

    world.deliver(subscribers, "notifications.notify_join_request_declined", _decided())

    assert world.notifications.rows == {}


def test_a_promotion_is_delivered_at_night_and_opens_the_event() -> None:
    world = _world()
    world.now = NIGHT
    subscribers = build_joins_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_waitlist_promoted",
        {
            "participation_id": str(uuid4()),
            "waitlist_entry_id": str(uuid4()),
            "request_id": None,
            "event_id": str(EVENT_ID),
            "user_id": str(REQUESTER),
            "promoted_at": "2026-12-05T18:30:00+00:00",
            "confirm_by": "2026-12-06T18:30:00+00:00",
        },
    )

    [row] = world.notifications.of(REQUESTER)
    stored = row.notification
    assert stored.type is NotificationType.WAITLIST_PROMOTED
    assert stored.delivery_status is DeliveryStatus.PENDING
    assert stored.target.type is NotificationTargetType.EVENT
    assert len(world.outbox.jobs) == 1


def test_a_released_seat_tells_the_user_and_other_end_reasons_do_not() -> None:
    world = _world()
    subscribers = build_joins_subscribers(world.deps())
    ended = {
        "participation_id": str(uuid4()),
        "event_id": str(EVENT_ID),
        "user_id": str(REQUESTER),
        "was_confirmed": False,
        "after_organizer_change": False,
        "ended_at": "2026-12-05T07:00:00+00:00",
    }

    for reason in ("self", "removed_by_moderation", "blocked", "account_closed"):
        world.deliver(
            subscribers, "notifications.notify_seat_released", {**ended, "end_reason": reason}
        )
    assert world.notifications.rows == {}

    world.deliver(
        subscribers, "notifications.notify_seat_released", {**ended, "end_reason": "released"}
    )
    [row] = world.notifications.of(REQUESTER)
    stored = row.notification
    assert stored.type is NotificationType.EVENT_CANCELLED
    assert stored.variant is NotificationVariant.SEAT_RELEASED
    assert stored.target.type is NotificationTargetType.EVENT


def test_a_waitlist_closed_at_the_start_tells_the_user_and_a_cancelled_event_does_not() -> None:
    world = _world()
    subscribers = build_joins_subscribers(world.deps())
    closed = {
        "waitlist_entry_id": str(uuid4()),
        "request_id": None,
        "event_id": str(EVENT_ID),
        "user_id": str(REQUESTER),
        "closed_at": "2026-12-05T07:00:00+00:00",
    }

    world.deliver(
        subscribers,
        "notifications.notify_no_seat_at_start",
        {**closed, "reason": "event_cancelled"},
    )
    assert world.notifications.rows == {}

    world.deliver(
        subscribers, "notifications.notify_no_seat_at_start", {**closed, "reason": "event_started"}
    )
    [row] = world.notifications.of(REQUESTER)
    assert row.notification.variant is NotificationVariant.NO_SEAT_AT_START
    assert row.params == {"event_title": "Board games"}


def test_an_erased_requester_gets_nothing() -> None:
    world = _world(accounts=Accounts(erased=[REQUESTER]))
    subscribers = build_joins_subscribers(world.deps())

    world.deliver(subscribers, "notifications.notify_join_request_declined", _decided())

    assert world.notifications.rows == {}
