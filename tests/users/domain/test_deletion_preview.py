from uuid import UUID, uuid4

from app.common.contracts.event_membership import (
    EventParticipationCounts,
    UserActiveParticipationCounts,
)
from app.modules.users.domain.entities import DeletionPreview
from app.modules.users.domain.rules.deletion_preview import (
    ERASURE_WORKING_DAYS,
    deletion_preview,
)

NO_PARTICIPATIONS = UserActiveParticipationCounts(going_count=0, waitlist_count=0, pending_count=0)


def _counts(event_id: UUID, *, going: int) -> EventParticipationCounts:
    return EventParticipationCounts(
        event_id=event_id,
        going_count=going,
        seats_left=5,
        confirmed_count=0,
        unconfirmed_count=going,
        pending_count=7,
        waitlist_count=9,
    )


def test_erasure_takes_fifteen_working_days() -> None:
    assert ERASURE_WORKING_DAYS == 15


def test_an_account_without_events_or_participations_loses_nothing() -> None:
    assert deletion_preview((), {}, NO_PARTICIPATIONS) == DeletionPreview(
        future_organized_events=0,
        notified_participants=0,
        active_joins=0,
        waitlist_entries=0,
        erasure_working_days=15,
    )


def test_notified_participants_are_the_going_participants_of_the_organized_events() -> None:
    first, second, foreign = uuid4(), uuid4(), uuid4()
    counts = {
        first: _counts(first, going=3),
        second: _counts(second, going=4),
        foreign: _counts(foreign, going=50),
    }

    preview = deletion_preview([first, second], counts, NO_PARTICIPATIONS)

    assert (preview.future_organized_events, preview.notified_participants) == (2, 7)


def test_an_event_without_counts_is_cancelled_and_notifies_nobody() -> None:
    known, unknown = uuid4(), uuid4()

    preview = deletion_preview(
        [known, unknown], {known: _counts(known, going=2)}, NO_PARTICIPATIONS
    )

    assert (preview.future_organized_events, preview.notified_participants) == (2, 2)


def test_an_event_listed_twice_is_counted_once() -> None:
    event_id = uuid4()

    preview = deletion_preview(
        [event_id, event_id], {event_id: _counts(event_id, going=3)}, NO_PARTICIPATIONS
    )

    assert (preview.future_organized_events, preview.notified_participants) == (1, 3)


def test_active_joins_are_going_plus_pending_and_waitlist_entries_are_separate() -> None:
    own = UserActiveParticipationCounts(going_count=2, waitlist_count=4, pending_count=1)

    preview = deletion_preview((), {}, own)

    assert (preview.active_joins, preview.waitlist_entries) == (3, 4)
