import asyncio
from datetime import UTC, datetime
from typing import Any, cast

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.users.application.dto import OwnProfileDto
from app.modules.users.application.use_cases.set_commercial_status import (
    SetCommercialStatusUseCase,
)
from app.modules.users.domain.entities import AppProfile, CommercialChange
from app.modules.users.domain.enums import CommercialSetBy
from app.modules.users.domain.exceptions import CommercialSetByModeratorError
from tests.users.fakes import (
    AutomatedDecisionReaderFake,
    OrganizerStatsFake,
    OutboxSpy,
    ProfileRepositoryFake,
    ReliabilityReaderFake,
    UnitOfWorkSpy,
    make_app_profile,
    make_profile_sources,
)

NOW = datetime(2026, 11, 27, 6, 0, tzinfo=UTC)


class Harness:
    def __init__(
        self, profile: AppProfile, *, organizer_stats: OrganizerStatsFake | None = None
    ) -> None:
        self.profile = profile
        self.profiles = ProfileRepositoryFake(profile)
        self.outbox = OutboxSpy()
        self.unit_of_work = UnitOfWorkSpy()
        self.use_case = SetCommercialStatusUseCase(
            cast(Any, self.profiles),
            make_profile_sources(organizer_stats=organizer_stats),
            cast(Any, ReliabilityReaderFake()),
            cast(Any, AutomatedDecisionReaderFake()),
            cast(Any, self.outbox),
            self.unit_of_work,
            clock=lambda: NOW,
        )

    def set(self, is_commercial: bool) -> OwnProfileDto:
        return asyncio.run(self.use_case.execute(self.profile.user_id, is_commercial, "ru"))


def test_turning_the_badge_on_records_the_user_and_emits_the_event() -> None:
    harness = Harness(make_app_profile())

    own = harness.set(True)

    assert harness.profiles.locked == [harness.profile.user_id]
    assert harness.profiles.commercial_writes == [
        CommercialChange(is_commercial=True, set_by=CommercialSetBy.USER, set_at=NOW)
    ]
    (event,) = harness.outbox.events
    assert event.name == "users.user.commercial_changed"
    assert event.payload == {
        "user_id": harness.profile.user_id,
        "is_commercial": True,
        "set_by": "user",
        "at": NOW,
    }
    assert harness.unit_of_work.commits == 1
    assert own.public.is_commercial is True
    assert own.commercial_set_by is CommercialSetBy.USER


@pytest.mark.parametrize(
    ("is_commercial", "set_by"),
    [(False, None), (True, CommercialSetBy.USER), (True, CommercialSetBy.MODERATOR)],
)
def test_the_current_value_writes_and_emits_nothing(
    is_commercial: bool, set_by: CommercialSetBy | None
) -> None:
    harness = Harness(make_app_profile(is_commercial=is_commercial, commercial_set_by=set_by))

    own = harness.set(is_commercial)

    assert harness.profiles.commercial_writes == []
    assert harness.outbox.events == []
    assert harness.unit_of_work.commits == 0
    assert own.commercial_set_by is set_by


def test_a_moderator_badge_cannot_be_cleared() -> None:
    harness = Harness(
        make_app_profile(is_commercial=True, commercial_set_by=CommercialSetBy.MODERATOR)
    )

    with pytest.raises(CommercialSetByModeratorError):
        harness.set(False)

    assert harness.profiles.commercial_writes == []
    assert harness.outbox.events == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


def test_a_user_badge_can_be_cleared() -> None:
    harness = Harness(make_app_profile(is_commercial=True, commercial_set_by=CommercialSetBy.USER))

    own = harness.set(False)

    assert harness.profiles.commercial_writes == [
        CommercialChange(is_commercial=False, set_by=CommercialSetBy.USER, set_at=NOW)
    ]
    (event,) = harness.outbox.events
    assert event.name == "users.user.commercial_changed"
    assert event.payload == {
        "user_id": harness.profile.user_id,
        "is_commercial": False,
        "set_by": "user",
        "at": NOW,
    }
    assert harness.unit_of_work.commits == 1
    assert own.public.is_commercial is False


def test_a_failing_read_port_leaves_nothing_committed() -> None:
    harness = Harness(make_app_profile(), organizer_stats=OrganizerStatsFake(failing=True))

    with pytest.raises(DependencyUnavailableError):
        harness.set(True)

    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)
