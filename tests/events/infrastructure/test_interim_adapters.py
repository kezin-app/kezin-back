"""The `INTERIM (epic 14)` adapters answer truthfully for modules that do not exist yet."""

import asyncio
import datetime as dt
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.event_membership import (
    ConfirmationState,
    JoinAvailability,
    UserActiveParticipationCounts,
    ViewerRelation,
)
from app.common.contracts.media import MediaNotFound
from app.common.contracts.participation_terms import EventAudienceSnapshot
from app.common.contracts.place_catalog import PlaceAvailabilityStatus
from app.modules.events.domain.entities import EventMembershipFacts
from app.modules.events.domain.enums import EventState, JoinPolicy
from app.modules.events.infrastructure.integrations.no_attendance_record_reader import (
    NoAttendanceRecordReader,
)
from app.modules.events.infrastructure.integrations.no_join_right_reader import NoJoinRightReader
from app.modules.events.infrastructure.integrations.no_media_attachments import NoMediaAttachments
from app.modules.events.infrastructure.integrations.no_participation_terms_applier import (
    NoParticipationTermsApplier,
)
from app.modules.events.infrastructure.integrations.no_participations_membership_reader import (
    NoParticipationsMembershipReader,
)
from app.modules.events.infrastructure.integrations.no_places_catalog_reader import (
    NoPlacesCatalogReader,
)
from app.modules.events.infrastructure.integrations.no_restriction_reader import (
    NoRestrictionReader,
)


def run(awaitable: Any) -> Any:
    return asyncio.run(awaitable)


class RepositoryFake:
    def __init__(self, *facts: EventMembershipFacts) -> None:
        self.facts = {fact.event_id: fact for fact in facts}

    async def get_membership_facts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventMembershipFacts]:
        return {id_: self.facts[id_] for id_ in event_ids if id_ in self.facts}


def fact(
    *,
    organizer_id: UUID | None = None,
    state: EventState = EventState.PUBLISHED,
    start_in: timedelta = timedelta(days=2),
    capacity: int = 10,
    policy: JoinPolicy = JoinPolicy.OPEN,
) -> EventMembershipFacts:
    return EventMembershipFacts(
        event_id=uuid4(),
        organizer_id=organizer_id or uuid4(),
        state=state,
        start_at=datetime.now(UTC) + start_in,
        capacity=capacity,
        join_policy=policy,
    )


def reader(*facts: EventMembershipFacts) -> NoParticipationsMembershipReader:
    return NoParticipationsMembershipReader(cast(Any, RepositoryFake(*facts)))


def test_nobody_has_a_relation_to_any_event() -> None:
    event_id, user_id = uuid4(), uuid4()
    memberships = reader()

    assert run(memberships.is_joined(event_id, user_id)) is False
    assert run(memberships.get_viewer_relation(event_id, user_id)) is ViewerRelation.NONE
    relations = run(memberships.get_user_relations(user_id, [event_id]))
    assert relations[event_id].relation is ViewerRelation.NONE
    assert relations[event_id].participation_id is None
    assert relations[event_id].confirmation is ConfirmationState.NONE
    assert run(memberships.list_joined_user_ids(event_id)) == ()
    assert run(memberships.list_waitlisted_user_ids(event_id)) == ()
    assert run(memberships.list_participants(event_id)) == ()
    assert run(memberships.count_joined(event_id)) == 0
    assert run(memberships.count_confirmations(event_id)) == 0
    assert run(memberships.get_going_counts_at_start([event_id])) == {event_id: 0}
    assert run(memberships.count_user_active(user_id)) == UserActiveParticipationCounts(0, 0, 0)


def test_an_event_has_capacity_minus_the_organizer_as_seats_and_no_other_count() -> None:
    event = fact(capacity=5)
    unknown = uuid4()

    counts = run(reader(event).get_counts([event.event_id, unknown]))

    assert set(counts) == {event.event_id}
    assert counts[event.event_id].seats_left == 4
    assert counts[event.event_id].going_count == 0
    assert counts[event.event_id].waitlist_count == 0
    assert counts[event.event_id].pending_count == 0


def test_join_availability_follows_state_start_policy_and_organizer() -> None:
    viewer = uuid4()
    open_event = fact()
    approval_event = fact(policy=JoinPolicy.APPROVAL)
    draft = fact(state=EventState.DRAFT)
    started = fact(start_in=-timedelta(minutes=5))
    own = fact(organizer_id=viewer, state=EventState.CANCELLED)
    facts = [open_event, approval_event, draft, started, own]

    availability = run(
        reader(*facts).get_join_availability([event.event_id for event in facts], viewer)
    )

    assert availability == {
        open_event.event_id: JoinAvailability.JOIN,
        approval_event.event_id: JoinAvailability.REQUEST,
        draft.event_id: JoinAvailability.UNAVAILABLE,
        started.event_id: JoinAvailability.UNAVAILABLE,
        own.event_id: JoinAvailability.MEMBER,
    }


def test_participation_terms_write_nothing_and_snapshot_nobody() -> None:
    applier = NoParticipationTermsApplier()
    now = datetime.now(UTC)
    empty = EventAudienceSnapshot((), (), ())

    assert run(applier.apply_event_terms(cast(Any, None), uuid4(), uuid4(), 2, now, now, None)) == (
        empty
    )
    assert run(applier.set_joinable(cast(Any, None), uuid4(), False, "hidden")) == empty


def test_no_place_exists_and_availability_is_unknown() -> None:
    places = NoPlacesCatalogReader()
    place_id, today = uuid4(), dt.date(2026, 12, 1)

    assert run(places.get_places([place_id], "ru")) == {}
    hours = run(places.get_day_hours(place_id, today, "ru"))
    assert (hours.date, hours.intervals, hours.checked_at) == (today, (), None)
    assert (
        run(places.check_availability(place_id, datetime.now(UTC), datetime.now(UTC)))
        is PlaceAvailabilityStatus.UNKNOWN
    )


def test_no_media_can_be_attached_and_release_and_retain_do_nothing() -> None:
    media = NoMediaAttachments()
    session = cast(Any, None)

    with pytest.raises(MediaNotFound):
        run(media.attach(session, uuid4(), [uuid4()], "event_photo", "events"))
    assert run(media.attach(session, uuid4(), [], "event_photo", "events")) == {}
    assert run(media.release(session, [uuid4()], "events")) is None
    assert run(media.retain(session, [uuid4()], datetime.now(UTC), "report")) is None


def test_nobody_is_restricted_holds_a_join_right_or_has_attendance_records() -> None:
    event_id, user_id = uuid4(), uuid4()
    attendances = NoAttendanceRecordReader()

    assert (
        run(NoRestrictionReader().get_active_restriction(user_id, "no_public_event_creation"))
        is None
    )
    right = run(NoJoinRightReader().get_join_right(event_id, user_id))
    assert (right.granted, right.via) == (False, None)
    assert run(attendances.has_participant_record(event_id)) is False
    assert run(attendances.get_recording_statuses([event_id])) == {
        event_id: RecordingStatus.PENDING
    }
    assert run(attendances.get_user_records(user_id, [event_id])) == {event_id: False}
