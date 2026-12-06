import asyncio
from uuid import uuid4

from app.core.dependencies import build_event_registry
from app.modules.invitations.domain.events import INVITATION_SENT, INVITATION_SENT_VERSION
from app.modules.notifications.application.subscribers.invitations import (
    INVITATION_SENT as CONSUMED_NAME,
)
from app.modules.notifications.application.subscribers.invitations import (
    INVITATION_SENT_VERSION as CONSUMED_VERSION,
)
from app.modules.notifications.application.subscribers.invitations import (
    build_invitations_subscribers,
)
from app.modules.notifications.domain.enums import NotificationType
from tests.notifications.application.subscribers._reaction_harness import (
    SESSION,
    Harness,
    envelope,
)
from tests.notifications.application.use_cases._reaction_doubles import Events, event_facts


def test_the_consumed_name_and_version_are_the_ones_invitations_emits() -> None:
    assert (CONSUMED_NAME, CONSUMED_VERSION) == (INVITATION_SENT, INVITATION_SENT_VERSION)
    assert build_event_registry().has(CONSUMED_NAME, CONSUMED_VERSION)


def test_one_subscriber_with_a_stable_name() -> None:
    [subscriber] = build_invitations_subscribers(Harness([], Events()).deps)

    assert (subscriber.name, subscriber.event_name, subscriber.event_version) == (
        "notifications.notify_invitation",
        "invitations.invitation.sent",
        1,
    )


def test_an_invitation_event_creates_n12_for_the_invitee_from_the_json_payload() -> None:
    event_id, sender, invitee = uuid4(), uuid4(), uuid4()
    harness = Harness([invitee], Events({event_id: event_facts(event_id)}))
    [subscriber] = build_invitations_subscribers(harness.deps)
    event = envelope(
        "invitations.invitation.sent",
        1,
        {
            "invitation_id": str(uuid4()),
            "event_id": str(event_id),
            "sender_id": str(sender),
            "invitee_id": str(invitee),
            "sent_at": "2026-12-07T07:00:00+00:00",
        },
    )

    asyncio.run(subscriber.handle(event, SESSION))

    [row] = harness.notifications.rows.values()
    assert (row.user_id, row.type, row.source_outbox_id) == (
        invitee,
        NotificationType.EVENT_INVITATION,
        event.outbox_id,
    )
    assert len(harness.outbox.jobs) == 1


def test_a_blocked_sender_creates_nothing() -> None:
    event_id, sender, invitee = uuid4(), uuid4(), uuid4()
    harness = Harness(
        [invitee], Events({event_id: event_facts(event_id)}), blocked={(invitee, sender)}
    )
    [subscriber] = build_invitations_subscribers(harness.deps)

    asyncio.run(
        subscriber.handle(
            envelope(
                "invitations.invitation.sent",
                1,
                {
                    "invitation_id": str(uuid4()),
                    "event_id": str(event_id),
                    "sender_id": str(sender),
                    "invitee_id": str(invitee),
                    "sent_at": "2026-12-07T07:00:00+00:00",
                },
            ),
            SESSION,
        )
    )

    assert harness.notifications.rows == {}
