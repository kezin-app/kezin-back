import asyncio
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.users.application.dto import OwnProfileDto, UpdateProfileCommand
from app.modules.users.application.use_cases.update_own_profile import UpdateOwnProfileUseCase
from app.modules.users.domain.entities import AppProfile, ProfileChange
from app.modules.users.domain.enums import Gender, SpokenLanguage
from app.modules.users.domain.exceptions import (
    AppAccountMissingError,
    CatalogItemInvalidError,
    InvalidDisplayNameError,
)
from tests.users.fakes import (
    SYNTHETIC_CITY_ID,
    AutomatedDecisionReaderFake,
    CatalogReaderFake,
    OrganizerStatsFake,
    PassScreening,
    ProfileRepositoryFake,
    ReliabilityReaderFake,
    UnitOfWorkSpy,
    make_app_profile,
    make_profile_sources,
)

NOW = datetime(2026, 11, 27, 6, 0, tzinfo=UTC)
INTEREST_ID = UUID("6f7c1d1e-2f43-4bd0-9e1a-6c2f1f0a5b01")


def _command(**fields: Any) -> UpdateProfileCommand:
    values: dict[str, Any] = {
        "display_name": None,
        "interest_ids": None,
        "spoken_languages": None,
        "city_id": None,
        "is_gender_set": False,
        "gender": None,
        "language": "ru",
    }
    values.update(fields)
    return UpdateProfileCommand(**values)


class Harness:
    def __init__(
        self, profile: AppProfile, *, organizer_stats: OrganizerStatsFake | None = None
    ) -> None:
        self.profile = profile
        self.profiles = ProfileRepositoryFake(profile)
        self.unit_of_work = UnitOfWorkSpy()
        catalogs = CatalogReaderFake(INTEREST_ID)
        self.use_case = UpdateOwnProfileUseCase(
            cast(Any, self.profiles),
            cast(Any, PassScreening()),
            cast(Any, catalogs),
            make_profile_sources(catalogs=catalogs, organizer_stats=organizer_stats),
            cast(Any, ReliabilityReaderFake()),
            cast(Any, AutomatedDecisionReaderFake()),
            self.unit_of_work,
            clock=lambda: NOW,
        )

    def update(self, command: UpdateProfileCommand) -> OwnProfileDto:
        return asyncio.run(self.use_case.execute(self.profile.user_id, command))


def test_the_display_name_is_stored_trimmed() -> None:
    harness = Harness(make_app_profile())

    own = harness.update(_command(display_name="  Aigerim  "))

    assert harness.profiles.locked == [harness.profile.user_id]
    assert harness.profiles.profile_writes == [ProfileChange(display_name="Aigerim")]
    assert harness.unit_of_work.commits == 1
    assert own.public.display_name == "Aigerim"


def test_only_the_sent_fields_are_changed() -> None:
    harness = Harness(make_app_profile(gender=Gender.MALE))

    own = harness.update(
        _command(interest_ids=(INTEREST_ID,), spoken_languages=(SpokenLanguage.KK,))
    )

    assert harness.profiles.profile_writes == [
        ProfileChange(interest_ids=(INTEREST_ID,), spoken_languages=(SpokenLanguage.KK,))
    ]
    assert own.public.display_name == "Synthetic Person"
    assert [item.id for item in own.public.interests] == [INTEREST_ID]
    assert own.public.spoken_languages == (SpokenLanguage.KK,)
    assert own.gender is Gender.MALE


def test_gender_null_clears_the_stored_gender() -> None:
    harness = Harness(make_app_profile(gender=Gender.FEMALE))

    own = harness.update(_command(is_gender_set=True, gender=None))

    assert harness.profiles.profile_writes == [ProfileChange(is_gender_set=True, gender=None)]
    assert own.gender is None


def test_an_unknown_city_writes_nothing() -> None:
    harness = Harness(make_app_profile())

    with pytest.raises(CatalogItemInvalidError) as raised:
        harness.update(_command(city_id=uuid4()))

    assert raised.value.details["field_errors"][0]["field_name"] == "city_id"
    assert harness.profiles.profile_writes == []
    assert harness.unit_of_work.commits == 0


def test_an_unknown_interest_writes_nothing() -> None:
    harness = Harness(make_app_profile())

    with pytest.raises(CatalogItemInvalidError):
        harness.update(_command(interest_ids=(INTEREST_ID, uuid4())))

    assert harness.profiles.profile_writes == []


def test_a_name_too_short_after_the_trim_is_invalid() -> None:
    harness = Harness(make_app_profile())

    with pytest.raises(InvalidDisplayNameError):
        harness.update(_command(display_name="  A  "))

    assert harness.profiles.profile_writes == []


def test_the_known_city_is_accepted() -> None:
    harness = Harness(make_app_profile())

    harness.update(_command(city_id=SYNTHETIC_CITY_ID))

    assert harness.profiles.profile_writes == [ProfileChange(city_id=SYNTHETIC_CITY_ID)]


def test_a_failed_write_rolls_back() -> None:
    harness = Harness(make_app_profile())

    async def failing(*args: Any) -> None:
        raise RuntimeError("synthetic")

    harness.profiles.update_profile = failing

    with pytest.raises(RuntimeError):
        harness.update(_command(display_name="Aigerim"))

    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


def test_a_failing_read_port_leaves_nothing_committed() -> None:
    harness = Harness(make_app_profile(), organizer_stats=OrganizerStatsFake(failing=True))

    with pytest.raises(DependencyUnavailableError):
        harness.update(_command(display_name="Aigerim"))

    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


def test_a_missing_row_is_a_defect() -> None:
    harness = Harness(make_app_profile())
    harness.profiles.profiles.clear()

    with pytest.raises(AppAccountMissingError):
        harness.update(_command(display_name="Aigerim"))

    assert harness.profiles.profile_writes == []
    assert harness.unit_of_work.commits == 0
