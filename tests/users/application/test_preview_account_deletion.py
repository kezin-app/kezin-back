import asyncio
from collections.abc import Mapping, Sequence
from uuid import UUID, uuid4

import pytest

from app.common.contracts.event_membership import (
    EventParticipationCounts,
    UserActiveParticipationCounts,
)
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.users.application.use_cases.preview_account_deletion import (
    PreviewAccountDeletionUseCase,
)
from app.modules.users.domain.entities import DeletionPreview
from app.modules.users.infrastructure.integrations.empty_event_membership_reader import (
    EmptyEventMembershipReader,
)
from app.modules.users.infrastructure.integrations.empty_event_reader import EmptyEventReader


class EventsFake(EmptyEventReader):
    def __init__(self, *event_ids: UUID, failing: bool = False) -> None:
        self.event_ids = event_ids
        self.failing = failing
        self.organizers: list[UUID] = []

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        if self.failing:
            raise DependencyUnavailableError("events")
        self.organizers.append(organizer_id)
        return self.event_ids


class MembershipsFake(EmptyEventMembershipReader):
    def __init__(
        self,
        going: Mapping[UUID, int] | None = None,
        own: UserActiveParticipationCounts | None = None,
        *,
        failing: bool = False,
        failing_counts: bool = False,
    ) -> None:
        self.failing_counts = failing_counts
        self.going = dict(going or {})
        self.own = own or UserActiveParticipationCounts(0, 0, 0)
        self.failing = failing
        self.count_requests: list[list[UUID]] = []
        self.users: list[UUID] = []

    async def get_counts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventParticipationCounts]:
        if self.failing_counts:
            raise DependencyUnavailableError("participations")
        self.count_requests.append(list(event_ids))
        return {
            event_id: EventParticipationCounts(
                event_id=event_id,
                going_count=self.going[event_id],
                seats_left=0,
                confirmed_count=0,
                unconfirmed_count=0,
                pending_count=0,
                waitlist_count=0,
            )
            for event_id in event_ids
            if event_id in self.going
        }

    async def count_user_active(self, user_id: UUID) -> UserActiveParticipationCounts:
        if self.failing:
            raise DependencyUnavailableError("participations")
        self.users.append(user_id)
        return self.own


def _preview(events: EventsFake, memberships: MembershipsFake, user_id: UUID) -> DeletionPreview:
    return asyncio.run(PreviewAccountDeletionUseCase(events, memberships).execute(user_id))


def test_the_interim_adapters_give_a_preview_of_zeros() -> None:
    preview = asyncio.run(
        PreviewAccountDeletionUseCase(EmptyEventReader(), EmptyEventMembershipReader()).execute(
            uuid4()
        )
    )

    assert preview == DeletionPreview(
        future_organized_events=0,
        notified_participants=0,
        active_joins=0,
        waitlist_entries=0,
        erasure_working_days=15,
    )


def test_the_preview_counts_the_users_events_their_participants_and_own_participations() -> None:
    user_id, first, second = uuid4(), uuid4(), uuid4()
    events = EventsFake(first, second)
    memberships = MembershipsFake(
        {first: 3, second: 5},
        UserActiveParticipationCounts(going_count=2, waitlist_count=1, pending_count=4),
    )

    preview = _preview(events, memberships, user_id)

    assert preview == DeletionPreview(
        future_organized_events=2,
        notified_participants=8,
        active_joins=6,
        waitlist_entries=1,
        erasure_working_days=15,
    )
    assert events.organizers == [user_id]
    assert memberships.count_requests == [[first, second]]
    assert memberships.users == [user_id]


def test_counts_are_not_requested_for_a_user_without_upcoming_events() -> None:
    memberships = MembershipsFake()

    _preview(EventsFake(), memberships, uuid4())

    assert memberships.count_requests == []


@pytest.mark.parametrize(
    ("events", "memberships"),
    [
        (EventsFake(failing=True), MembershipsFake()),
        (EventsFake(), MembershipsFake(failing=True)),
        (EventsFake(uuid4()), MembershipsFake(failing_counts=True)),
    ],
)
def test_a_port_failure_propagates_instead_of_default_figures(
    events: EventsFake, memberships: MembershipsFake
) -> None:
    with pytest.raises(DependencyUnavailableError) as raised:
        _preview(events, memberships, uuid4())

    assert raised.value.code == "DEPENDENCY_UNAVAILABLE"
