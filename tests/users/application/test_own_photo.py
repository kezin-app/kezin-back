import asyncio
from collections.abc import Mapping, Sequence
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.contracts.media import (
    MediaImageValue,
    MediaNotFound,
    MediaNotReady,
    MediaPurposeMismatch,
)
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.users.application.use_cases.remove_own_photo import RemoveOwnPhotoUseCase
from app.modules.users.application.use_cases.set_own_photo import SetOwnPhotoUseCase
from app.modules.users.domain.enums import ProfilePhoto
from app.modules.users.domain.exceptions import (
    AppAccountMissingError,
    PhotoMediaNotFoundError,
    PhotoMediaNotReadyError,
    PhotoMediaPurposeMismatchError,
)
from tests.users.fakes import (
    DB_SESSION,
    AutomatedDecisionReaderFake,
    MediaReaderFake,
    ProfileRepositoryFake,
    ReliabilityReaderFake,
    UnitOfWorkSpy,
    make_app_profile,
    make_profile_sources,
)


class MediaServiceFake:
    """Records the calls of `MediaAttachmentService`; `attach_error` makes `attach` fail."""

    def __init__(self, attach_error: Exception | None = None) -> None:
        self.attach_error = attach_error
        self.calls: list[tuple[Any, ...]] = []

    async def attach(
        self,
        session: Any,
        owner_id: UUID,
        media_ids: Sequence[UUID],
        purpose: str,
        owner_module: str,
        ref_id: UUID | None = None,
    ) -> Mapping[UUID, MediaImageValue]:
        self.calls.append(("attach", owner_id, tuple(media_ids), purpose, owner_module, ref_id))
        if self.attach_error is not None:
            raise self.attach_error
        return {}

    async def release(
        self, session: Any, media_ids: Sequence[UUID], owner_module: str, ref_id: UUID | None = None
    ) -> None:
        self.calls.append(("release", tuple(media_ids), owner_module, ref_id))

    async def retain(self, *args: Any) -> None:
        raise AssertionError("not used by users photos")


class _DownReliabilityReader:
    async def get_own_reliability(self, user_id: UUID) -> Any:
        raise DependencyUnavailableError("reliability")


class Harness:
    def __init__(
        self,
        photo: ProfilePhoto = ProfilePhoto.AVATAR,
        *,
        media: MediaServiceFake | None = None,
        current: UUID | None = None,
        image: MediaImageValue | None = None,
    ) -> None:
        profile = make_app_profile(avatar_media_id=current)
        self.profile = profile
        self.profiles = ProfileRepositoryFake(profile)
        self.media = media or MediaServiceFake()
        self.unit_of_work = UnitOfWorkSpy()
        sources = make_profile_sources(media=MediaReaderFake(*([image] if image else [])))
        common: tuple[Any, ...] = (
            cast(Any, self.profiles),
            cast(Any, self.media),
            DB_SESSION,
            sources,
            cast(Any, ReliabilityReaderFake()),
            cast(Any, AutomatedDecisionReaderFake()),
            self.unit_of_work,
            photo,
        )
        self.set_use_case = SetOwnPhotoUseCase(*common)
        self.remove_use_case = RemoveOwnPhotoUseCase(*common)

    def set(self, media_id: UUID) -> Any:
        return asyncio.run(self.set_use_case.execute(self.profile.user_id, media_id, "ru"))

    def remove(self) -> Any:
        return asyncio.run(self.remove_use_case.execute(self.profile.user_id, "ru"))


def _image(media_id: UUID) -> MediaImageValue:
    return MediaImageValue(media_id, "https://cdn.example.test/a.jpg", None, 10, 10)


def test_setting_attaches_writes_the_column_and_commits_once() -> None:
    new = uuid4()
    harness = Harness(image=_image(new))

    own = harness.set(new)

    user_id = harness.profile.user_id
    assert harness.media.calls == [("attach", user_id, (new,), "avatar", "users", user_id)]
    assert harness.profiles.locked == [user_id]
    assert harness.profiles.photo_writes == [(ProfilePhoto.AVATAR, new)]
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (1, 0)
    assert own.public.avatar is not None and own.public.avatar.media_id == new


def test_replacing_attaches_the_new_object_then_releases_the_previous_one() -> None:
    previous, new = uuid4(), uuid4()
    harness = Harness(current=previous)

    harness.set(new)

    user_id = harness.profile.user_id
    assert [call[0] for call in harness.media.calls] == ["attach", "release"]
    assert harness.media.calls[1] == ("release", (previous,), "users", user_id)


def test_setting_the_photo_that_is_already_set_releases_nothing() -> None:
    current = uuid4()
    harness = Harness(current=current)

    harness.set(current)

    assert [call[0] for call in harness.media.calls] == ["attach"]


def test_the_cover_uses_the_cover_purpose() -> None:
    harness = Harness(ProfilePhoto.COVER)

    harness.set(uuid4())

    assert harness.media.calls[0][3] == "cover"
    assert harness.profiles.photo_writes[0][0] is ProfilePhoto.COVER


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (MediaNotFound(), PhotoMediaNotFoundError),
        (MediaNotReady(), PhotoMediaNotReadyError),
        (MediaPurposeMismatch(), PhotoMediaPurposeMismatchError),
    ],
)
def test_a_media_failure_keeps_the_previous_photo_and_rolls_back(
    raised: Exception, expected: type[Exception]
) -> None:
    previous = uuid4()
    harness = Harness(media=MediaServiceFake(raised), current=previous)

    with pytest.raises(expected):
        harness.set(uuid4())

    assert harness.profiles.photo_writes == []
    assert [call[0] for call in harness.media.calls] == ["attach"]
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


def test_a_failing_read_port_rolls_back_after_the_writes() -> None:
    harness = Harness()
    harness.set_use_case._reliabilities = cast(  # type: ignore[attr-defined]
        Any, _DownReliabilityReader()
    )

    with pytest.raises(DependencyUnavailableError):
        harness.set(uuid4())

    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


def test_a_missing_account_is_a_defect() -> None:
    harness = Harness()

    with pytest.raises(AppAccountMissingError):
        asyncio.run(harness.set_use_case.execute(uuid4(), uuid4(), "ru"))


def test_removing_releases_the_attachment_and_clears_the_column() -> None:
    current = uuid4()
    harness = Harness(current=current)

    own = harness.remove()

    user_id = harness.profile.user_id
    assert harness.media.calls == [("release", (current,), "users", user_id)]
    assert harness.profiles.photo_writes == [(ProfilePhoto.AVATAR, None)]
    assert own.public.avatar is None
    assert harness.unit_of_work.commits == 1


def test_removing_when_nothing_is_set_changes_nothing() -> None:
    harness = Harness()

    harness.remove()

    assert harness.media.calls == [] and harness.profiles.photo_writes == []
    assert harness.unit_of_work.commits == 1
