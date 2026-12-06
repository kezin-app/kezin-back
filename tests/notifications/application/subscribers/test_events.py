from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.core.dependencies import build_event_registry
from app.modules.notifications.application.subscribers.events import build_events_subscribers
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)
from app.modules.notifications.domain.rules.quiet_hours import ALMATY
from tests.notifications.application.subscribers._reaction_doubles import (
    NOW,
    Accounts,
    Events,
    World,
    facts,
)

EVENT_ID = uuid4()
ORGANIZER = uuid4()
START = "2026-12-10T14:00:00+00:00"
END = "2026-12-10T16:00:00+00:00"


def _world(event_type: Any = "public", accounts: Accounts | None = None) -> World:
    return World(
        events=Events(facts(EVENT_ID, organizer_id=ORGANIZER, event_type=event_type)),
        accounts=accounts or Accounts(),
    )


def _published(**changes: Any) -> dict[str, Any]:
    return {
        "event_id": str(EVENT_ID),
        "organizer_id": str(ORGANIZER),
        "type": "public",
        "title": "Board games",
        "start_at": START,
        "end_at": END,
        "via": "review_approved",
        "is_resume": False,
        **changes,
    }


def _changed(joined: list[UUID], waitlisted: list[UUID], **changes: Any) -> dict[str, Any]:
    return {
        "event_id": str(EVENT_ID),
        "organizer_id": str(ORGANIZER),
        "type": "public",
        "changed_fields": ["start_at", "location"],
        "old": {
            "start_at": START,
            "end_at": END,
            "location_text": "Abay 1",
            "meeting_point_text": None,
        },
        "new": {
            "start_at": "2026-12-10T15:00:00+00:00",
            "end_at": END,
            "location_text": "Abay 5",
            "meeting_point_text": None,
        },
        "schedule_or_place_changed": True,
        "joined_user_ids": [str(user_id) for user_id in joined],
        "waitlisted_user_ids": [str(user_id) for user_id in waitlisted],
        **changes,
    }


def _audience_event(**changes: Any) -> dict[str, Any]:
    return {
        "event_id": str(EVENT_ID),
        "organizer_id": str(ORGANIZER),
        "type": "public",
        **changes,
    }


def test_every_subscriber_names_an_event_version_the_producers_declare() -> None:
    registry = build_event_registry()
    subscribers = build_events_subscribers(World().deps())

    assert len({item.name for item in subscribers}) == len(subscribers) == 12
    for subscriber in subscribers:
        assert registry.has(subscriber.event_name, subscriber.event_version), subscriber.name


def test_a_reviewed_publication_tells_the_organizer() -> None:
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    outbox_id = world.deliver(subscribers, "notifications.notify_event_published", _published())

    [row] = world.notifications.of(ORGANIZER)
    stored = row.notification
    assert stored.type is NotificationType.EVENT_REVIEW_STATUS
    assert stored.variant is NotificationVariant.PUBLISHED
    assert stored.params == {"event_title": "Board games"}
    assert stored.target.type is NotificationTargetType.EVENT
    assert stored.target.event_id == EVENT_ID
    assert stored.source_outbox_id == outbox_id
    assert stored.delivery_status is DeliveryStatus.PENDING


def test_an_auto_approved_publication_tells_the_organizer_and_a_direct_one_does_not() -> None:
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers, "notifications.notify_event_published", _published(via="auto_approved")
    )
    assert len(world.notifications.of(ORGANIZER)) == 1

    for via in ("direct", "resubmitted", "restored", "reinstated"):
        world.deliver(subscribers, "notifications.notify_event_published", _published(via=via))
    assert len(world.notifications.of(ORGANIZER)) == 1


def test_a_publication_arms_the_check_off_schedule_at_the_end() -> None:
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    world.deliver(subscribers, "notifications.arm_check_off_on_published", _published(via="direct"))

    row = world.schedules.rows[EVENT_ID]
    assert (row.organizer_id, row.status) == (ORGANIZER, "scheduled")
    assert row.fire_at.isoformat() == END


def test_a_resume_rearms_a_skipped_schedule_but_never_a_sent_or_cancelled_one() -> None:
    world = _world()
    subscribers = build_events_subscribers(world.deps())
    world.deliver(subscribers, "notifications.arm_check_off_on_published", _published())
    world.schedules.rows[EVENT_ID].status = "skipped"

    world.deliver(
        subscribers,
        "notifications.arm_check_off_on_published",
        _published(is_resume=True, end_at="2026-12-10T18:00:00+00:00"),
    )
    assert world.schedules.rows[EVENT_ID].status == "scheduled"
    assert world.schedules.rows[EVENT_ID].fire_at.hour == 18

    for status in ("sent", "cancelled"):
        world.schedules.rows[EVENT_ID].status = status
        world.deliver(subscribers, "notifications.arm_check_off_on_published", _published())
        assert world.schedules.rows[EVENT_ID].status == status


def test_a_review_request_tells_the_organizer_the_event_is_under_review() -> None:
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_event_review_requested",
        _audience_event(title="Board games", reasons=["pilot"], review_round=1),
    )

    [row] = world.notifications.of(ORGANIZER)
    assert row.notification.variant is NotificationVariant.UNDER_REVIEW
    assert row.notification.params == {"event_title": "Board games"}


def test_a_declined_review_carries_the_rule_code_and_not_the_moderator_text() -> None:
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_event_review_declined",
        _audience_event(
            reason="Contains a phone 87001234567 and an address",
            rule_code="R-12",
            actor_id=str(uuid4()),
            case_id=str(uuid4()),
        ),
    )

    [row] = world.notifications.of(ORGANIZER)
    assert row.notification.variant is NotificationVariant.DECLINED
    assert row.params == {"event_title": "Board games", "rule_code": "R-12"}
    assert "8700" not in str(row.params)


def test_a_declined_review_without_a_rule_has_the_title_only() -> None:
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_event_review_declined",
        _audience_event(reason="x", rule_code=None, actor_id=str(uuid4()), case_id=None),
    )

    [row] = world.notifications.of(ORGANIZER)
    assert row.params == {"event_title": "Board games"}


def test_place_hours_and_photo_removal_are_n8_items_with_their_variants() -> None:
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_place_hours_conflict",
        _audience_event(place_id=str(uuid4()), start_at=START, end_at=END),
    )
    world.deliver(
        subscribers,
        "notifications.notify_event_photo_removed",
        _audience_event(media_id=str(uuid4()), reason_code="nudity"),
    )

    variants = {row.notification.variant for row in world.notifications.of(ORGANIZER)}
    assert variants == {NotificationVariant.PLACE_HOURS_CHANGED, NotificationVariant.PHOTO_REMOVED}
    assert all(
        row.notification.type is NotificationType.EVENT_REVIEW_STATUS
        and row.params == {"event_title": "Board games"}
        for row in world.notifications.of(ORGANIZER)
    )


def test_an_event_that_is_gone_creates_nothing() -> None:
    world = World()
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_event_photo_removed",
        _audience_event(media_id=str(uuid4()), reason_code="x"),
    )
    world.deliver(
        subscribers,
        "notifications.notify_event_cancelled",
        _audience_event(joined_user_ids=[str(uuid4())], waitlisted_user_ids=[]),
    )

    assert world.notifications.rows == {}


def test_a_schedule_change_tells_joined_and_waitlisted_users_with_old_and_new() -> None:
    joined, waitlisted = uuid4(), uuid4()
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    outbox_id = world.deliver(
        subscribers, "notifications.notify_event_changed", _changed([joined], [waitlisted])
    )

    for user_id in (joined, waitlisted):
        [row] = world.notifications.of(user_id)
        stored = row.notification
        assert stored.type is NotificationType.EVENT_CHANGED
        assert stored.merge_key == f"n4:{EVENT_ID}"
        assert stored.source_outbox_id == outbox_id
        assert row.params["old"] == {"start_at": START, "place_name": "Abay 1"}
        assert row.params["new"] == {
            "start_at": "2026-12-10T15:00:00+00:00",
            "place_name": "Abay 5",
        }
    assert world.notifications.of(ORGANIZER) == []


def test_a_private_event_change_leaves_the_location_texts_out() -> None:
    joined = uuid4()
    world = _world("private")
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_event_changed",
        _changed(
            [joined],
            [],
            type="private",
            changed_fields=["start_at", "location", "meeting_point"],
        ),
    )

    [row] = world.notifications.of(joined)
    assert row.params["old"] == {"start_at": START}
    assert row.params["new"] == {"start_at": "2026-12-10T15:00:00+00:00"}
    assert "Abay" not in str(row.params)


def test_an_edit_without_a_schedule_or_place_change_tells_nobody() -> None:
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_event_changed",
        _changed([uuid4()], [], changed_fields=["title"], schedule_or_place_changed=False),
    )

    assert world.notifications.rows == {}


def test_a_second_change_within_ten_minutes_merges_into_the_first_item() -> None:
    joined = uuid4()
    world = _world()
    subscribers = build_events_subscribers(world.deps())
    world.deliver(subscribers, "notifications.notify_event_changed", _changed([joined], []))

    world.now = NOW + timedelta(minutes=4)
    world.deliver(
        subscribers,
        "notifications.notify_event_changed",
        _changed(
            [joined],
            [],
            changed_fields=["start_at"],
            old={"start_at": "2026-12-10T15:00:00+00:00", "end_at": END},
            new={"start_at": "2026-12-10T16:30:00+00:00", "end_at": END},
        ),
    )

    [row] = world.notifications.of(joined)
    assert row.params["old"] == {"start_at": START, "place_name": "Abay 1"}
    assert row.params["new"] == {
        "start_at": "2026-12-10T16:30:00+00:00",
        "place_name": "Abay 5",
    }
    assert row.created_at == NOW + timedelta(minutes=4)
    assert len(world.outbox.jobs) == 2

    world.now = NOW + timedelta(minutes=30)
    world.deliver(subscribers, "notifications.notify_event_changed", _changed([joined], []))
    assert len(world.notifications.of(joined)) == 2


def test_an_n4_at_night_is_still_pushed_at_once() -> None:
    joined = uuid4()
    world = _world()
    world.now = datetime(2026, 12, 5, 2, 0, tzinfo=ALMATY)
    subscribers = build_events_subscribers(world.deps())

    world.deliver(subscribers, "notifications.notify_event_changed", _changed([joined], []))

    [row] = world.notifications.of(joined)
    assert row.notification.delivery_status is DeliveryStatus.PENDING
    assert len(world.outbox.jobs) == 1


def test_an_end_change_moves_the_schedule_and_other_edits_leave_it() -> None:
    world = _world()
    subscribers = build_events_subscribers(world.deps())
    world.deliver(subscribers, "notifications.arm_check_off_on_published", _published())

    world.deliver(
        subscribers,
        "notifications.arm_check_off_on_changed",
        _changed([], [], changed_fields=["start_at"]),
    )
    assert world.schedules.rows[EVENT_ID].fire_at.isoformat() == END

    world.deliver(
        subscribers,
        "notifications.arm_check_off_on_changed",
        _changed(
            [],
            [],
            changed_fields=["end_at"],
            new={"start_at": START, "end_at": "2026-12-10T19:00:00+00:00"},
        ),
    )
    assert world.schedules.rows[EVENT_ID].fire_at.isoformat() == "2026-12-10T19:00:00+00:00"


def test_a_cancellation_tells_the_snapshot_audience_and_cancels_the_schedule() -> None:
    joined, waitlisted = uuid4(), uuid4()
    world = _world()
    subscribers = build_events_subscribers(world.deps())
    world.deliver(subscribers, "notifications.arm_check_off_on_published", _published())
    payload = _audience_event(
        previous_state="published",
        reason_code="organizer_cancelled",
        joined_user_ids=[str(joined)],
        waitlisted_user_ids=[str(waitlisted)],
    )

    world.deliver(subscribers, "notifications.notify_event_cancelled", payload)
    world.deliver(subscribers, "notifications.cancel_check_off_on_cancelled", payload)

    for user_id in (joined, waitlisted):
        [row] = world.notifications.of(user_id)
        assert row.notification.type is NotificationType.EVENT_CANCELLED
        assert row.notification.variant is NotificationVariant.CANCELLED
        assert row.notification.delivery_status is DeliveryStatus.PENDING
        assert row.params == {"event_title": "Board games"}
    assert world.schedules.rows[EVENT_ID].status == "cancelled"


def test_a_user_in_both_snapshots_gets_one_item() -> None:
    both = uuid4()
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_event_cancelled",
        _audience_event(joined_user_ids=[str(both)], waitlisted_user_ids=[str(both)]),
    )

    assert len(world.notifications.of(both)) == 1


def test_a_hide_by_a_moderator_or_a_removal_tells_the_audience_a_stop_word_hit_does_not() -> None:
    joined = uuid4()
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_event_hidden",
        _audience_event(
            reason_kind="stop_word_match",
            reason="stop word",
            joined_user_ids=[str(joined)],
            waitlisted_user_ids=[],
        ),
    )
    assert world.notifications.rows == {}

    for kind in ("moderator", "removed"):
        world.deliver(
            subscribers,
            "notifications.notify_event_hidden",
            _audience_event(
                reason_kind=kind,
                reason="rules",
                joined_user_ids=[str(joined)],
                waitlisted_user_ids=[],
            ),
        )
    items = world.notifications.of(joined)
    assert len(items) == 2
    assert {row.notification.variant for row in items} == {NotificationVariant.NO_LONGER_AVAILABLE}


def test_an_unpublish_tells_the_audience_only_when_the_event_was_published() -> None:
    joined = uuid4()
    world = _world()
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_event_unpublished",
        _audience_event(
            previous_state="under_review",
            reason="owner suspended",
            joined_user_ids=[str(joined)],
            waitlisted_user_ids=[],
        ),
    )
    assert world.notifications.rows == {}

    world.deliver(
        subscribers,
        "notifications.notify_event_unpublished",
        _audience_event(
            previous_state="published",
            reason="rules",
            joined_user_ids=[str(joined)],
            waitlisted_user_ids=[],
        ),
    )
    [row] = world.notifications.of(joined)
    assert row.notification.variant is NotificationVariant.UNPUBLISHED


def test_erased_and_inactive_audience_members_get_nothing() -> None:
    erased, suspended, active = uuid4(), uuid4(), uuid4()
    world = _world(accounts=Accounts({suspended: "suspended"}, erased=[erased]))
    subscribers = build_events_subscribers(world.deps())

    world.deliver(
        subscribers,
        "notifications.notify_event_cancelled",
        _audience_event(
            joined_user_ids=[str(erased), str(suspended), str(active)], waitlisted_user_ids=[]
        ),
    )

    assert [row.notification.user_id for row in world.notifications.rows.values()] == [active]


def test_a_redelivered_cancellation_creates_no_second_item() -> None:
    joined = uuid4()
    world = _world()
    subscribers = build_events_subscribers(world.deps())
    payload = _audience_event(joined_user_ids=[str(joined)], waitlisted_user_ids=[])

    outbox_id = world.deliver(subscribers, "notifications.notify_event_cancelled", payload)
    world.deliver(subscribers, "notifications.notify_event_cancelled", payload, outbox_id=outbox_id)

    assert len(world.notifications.of(joined)) == 1
