import asyncio
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.contracts.attendance_stats import ProfileAttendanceStats
from app.common.contracts.media import MediaImageValue
from app.common.contracts.organizer_event_stats import OrganizerEventStats
from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.users.application.dto import ProfileSources, PublicProfileDto
from app.modules.users.application.use_cases.get_public_profile import GetPublicProfileUseCase
from app.modules.users.domain.entities import AppProfile
from app.modules.users.domain.enums import UserRole, UserStatus
from app.modules.users.domain.exceptions import ProfileNotAvailableError, UserDeletedError
from tests.users.fakes import (
    AttendanceStatsFake,
    BlockReaderFake,
    CatalogReaderFake,
    MediaReaderFake,
    OrganizerStatsFake,
    ProfileRepositoryFake,
    make_app_profile,
    make_profile_sources,
)

NOW = datetime(2026, 11, 27, 6, 0, tzinfo=UTC)
VIEWER_ID = uuid4()


def _view(
    profile: AppProfile,
    *,
    viewer_id: UUID = VIEWER_ID,
    blocks: BlockReaderFake | None = None,
    sources: ProfileSources | None = None,
    user_id: UUID | None = None,
    language: str = "ru",
) -> PublicProfileDto:
    use_case = GetPublicProfileUseCase(
        cast(Any, ProfileRepositoryFake(profile)),
        cast(Any, blocks or BlockReaderFake()),
        sources or make_profile_sources(),
        clock=lambda: NOW,
    )
    return asyncio.run(use_case.execute(viewer_id, user_id or profile.user_id, language))


def test_an_active_profile_shows_its_public_facts() -> None:
    interest = uuid4()
    profile = make_app_profile(interest_ids=(interest, uuid4()), is_commercial=True)

    view = _view(
        profile,
        sources=make_profile_sources(catalogs=CatalogReaderFake(interest)),
        language="kk",
    )

    assert view.user_id == profile.user_id
    assert view.display_name == "Synthetic Person"
    assert view.city.name == "Almaty-kk"
    assert [item.id for item in view.interests] == [interest]
    assert view.months_on_platform == 10
    assert view.is_commercial is True
    assert (view.avatar, view.cover) == (None, None)
    assert (view.stats.events_created, view.stats.events_attended) == (0, 0)
    assert view.stats.reputation is None


def test_the_viewer_s_own_id_returns_the_public_view() -> None:
    profile = make_app_profile()

    assert _view(profile, viewer_id=profile.user_id).user_id == profile.user_id


def test_a_suspended_account_is_visible() -> None:
    assert _view(make_app_profile(status=UserStatus.SUSPENDED)).display_name == "Synthetic Person"


@pytest.mark.parametrize("status", [UserStatus.DELETION_REQUESTED, UserStatus.DELETED])
def test_a_deleted_or_pending_account_is_gone(status: UserStatus) -> None:
    with pytest.raises(UserDeletedError):
        _view(make_app_profile(status=status, display_name=None))


@pytest.mark.parametrize(
    ("role", "status"),
    [(UserRole.USER, UserStatus.BANNED), (UserRole.MODERATOR, UserStatus.ACTIVE)],
)
def test_a_banned_or_staff_account_is_not_available(role: UserRole, status: UserStatus) -> None:
    with pytest.raises(ProfileNotAvailableError):
        _view(make_app_profile(role=role, status=status))


def test_an_unknown_id_is_not_available() -> None:
    with pytest.raises(ProfileNotAvailableError):
        _view(make_app_profile(), user_id=uuid4())


def test_an_owner_who_blocked_the_viewer_is_not_available() -> None:
    profile = make_app_profile()

    with pytest.raises(ProfileNotAvailableError):
        _view(profile, blocks=BlockReaderFake((profile.user_id, VIEWER_ID)))


def test_a_block_by_the_viewer_does_not_hide_the_profile() -> None:
    profile = make_app_profile()

    assert _view(profile, blocks=BlockReaderFake((VIEWER_ID, profile.user_id))) is not None


def test_a_failing_stats_port_answers_dependency_unavailable() -> None:
    with pytest.raises(DependencyUnavailableError):
        _view(
            make_app_profile(),
            sources=make_profile_sources(organizer_stats=OrganizerStatsFake(failing=True)),
        )


def test_reputation_appears_once_an_event_was_held() -> None:
    stats = OrganizerEventStats(
        events_created=4, events_held=2, cancellations_90d=1, force_majeure_cancellations_90d=0
    )

    view = _view(
        make_app_profile(), sources=make_profile_sources(organizer_stats=OrganizerStatsFake(stats))
    )

    assert view.stats.events_created == 4
    assert view.stats.reputation is not None
    assert view.stats.reputation.events_held == 2
    assert view.stats.reputation.attendance_rate_percent is None
    assert view.stats.reputation.cancellations_90d == 1


def test_the_avatar_comes_from_the_media_reader() -> None:
    media_id = uuid4()
    image = MediaImageValue(
        media_id=media_id, url="https://media.invalid/a.jpg", alt_text=None, width=1, height=1
    )

    view = _view(
        make_app_profile(avatar_media_id=media_id),
        sources=make_profile_sources(media=MediaReaderFake(image)),
    )

    assert view.avatar == image


def test_a_city_the_catalog_does_not_know_is_a_dependency_state_error() -> None:
    class NoCities(CatalogReaderFake):
        async def get_cities(self, ids: Any, language: str) -> dict[UUID, Any]:
            return {}

    with pytest.raises(InvalidDependencyStateError):
        _view(make_app_profile(), sources=make_profile_sources(catalogs=NoCities()))


@pytest.mark.parametrize(("recorded_events_held", "shown_rate"), [(5, 80), (2, None)])
def test_attendance_figures_come_from_the_attendance_port(
    recorded_events_held: int, shown_rate: int | None
) -> None:
    attendance = ProfileAttendanceStats(
        events_attended=7,
        recorded_events_held=recorded_events_held,
        participant_records_on_held=8,
        confirmations_on_held=10,
        attendance_rate_percent=80,
    )
    organizer = OrganizerEventStats(
        events_created=6, events_held=5, cancellations_90d=0, force_majeure_cancellations_90d=0
    )

    view = _view(
        make_app_profile(),
        sources=make_profile_sources(
            organizer_stats=OrganizerStatsFake(organizer),
            attendance_stats=AttendanceStatsFake(attendance),
        ),
    )

    assert view.stats.events_attended == 7
    assert view.stats.reputation is not None
    assert view.stats.reputation.attendance_rate_percent == shown_rate


def test_an_interest_no_longer_active_is_left_out() -> None:
    active, inactive = uuid4(), uuid4()

    view = _view(
        make_app_profile(interest_ids=(active, inactive)),
        sources=make_profile_sources(
            catalogs=CatalogReaderFake(active, inactive, inactive=[inactive])
        ),
    )

    assert [item.id for item in view.interests] == [active]
