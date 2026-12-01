import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.modules.users.domain.entities import AppProfile
from app.modules.users.domain.enums import Gender, SpokenLanguage, UserRole, UserStatus
from app.modules.users.domain.interfaces.repositories import ProfileMediaKind
from app.modules.users.public.moderation_target_reader import UsersModerationTargetReader

VIEWER = uuid4()
AVATAR = uuid4()
COVER = uuid4()
CITY = uuid4()
INTEREST = uuid4()


def _profile(
    *,
    role: UserRole = UserRole.USER,
    status: UserStatus = UserStatus.ACTIVE,
    display_name: str | None = "Aliya",
    avatar_media_id: UUID | None = AVATAR,
    cover_media_id: UUID | None = COVER,
) -> AppProfile:
    return AppProfile(
        user_id=uuid4(),
        role=role,
        status=status,
        display_name=display_name,
        gender=Gender.FEMALE,
        city_id=CITY,
        interest_ids=(INTEREST,),
        spoken_languages=(SpokenLanguage.RU, SpokenLanguage.KK),
        avatar_media_id=avatar_media_id,
        cover_media_id=cover_media_id,
        is_commercial=True,
        commercial_set_by=None,
        created_at=datetime(2026, 11, 1, 10, 0, tzinfo=UTC),
    )


class TargetsFake:
    def __init__(self, *profiles: AppProfile) -> None:
        self.profiles = list(profiles)
        self.reads = 0

    async def get_profile(self, user_id: UUID) -> AppProfile | None:
        self.reads += 1
        return next((p for p in self.profiles if p.user_id == user_id), None)

    async def get_profile_by_media(
        self, media_id: UUID, kind: ProfileMediaKind
    ) -> AppProfile | None:
        self.reads += 1
        for profile in self.profiles:
            used = (
                profile.avatar_media_id
                if kind is ProfileMediaKind.AVATAR
                else profile.cover_media_id
            )
            if used == media_id:
                return profile
        return None


def _snapshot(profile: AppProfile, target_type: str, target_id: UUID, viewer: UUID | None = VIEWER):
    return asyncio.run(
        UsersModerationTargetReader(TargetsFake(profile)).snapshot(target_type, target_id, viewer)
    )


def test_the_reader_serves_the_three_profile_types() -> None:
    assert UsersModerationTargetReader.supported_types == {"user", "avatar", "cover_photo"}


def test_a_user_snapshot_copies_the_profile_without_the_private_gender() -> None:
    profile = _profile()

    snapshot = _snapshot(profile, "user", profile.user_id)

    assert snapshot is not None
    assert (snapshot.target_type, snapshot.target_id) == ("user", profile.user_id)
    assert snapshot.owner_user_id == profile.user_id
    assert snapshot.title == "Aliya"
    assert snapshot.media_ids == (AVATAR, COVER)
    assert snapshot.is_removed is False
    assert snapshot.payload == {
        "user_id": str(profile.user_id),
        "display_name": "Aliya",
        "city_id": str(CITY),
        "interest_ids": [str(INTEREST)],
        "spoken_languages": ["ru", "kk"],
        "avatar_media_id": str(AVATAR),
        "cover_media_id": str(COVER),
        "is_commercial": True,
        "status": "active",
        "created_at": "2026-11-01T10:00:00+00:00",
    }


def test_a_user_without_images_has_no_media_ids() -> None:
    profile = _profile(avatar_media_id=None, cover_media_id=None)

    snapshot = _snapshot(profile, "user", profile.user_id)

    assert snapshot is not None
    assert snapshot.media_ids == ()
    assert snapshot.payload["avatar_media_id"] is None


@pytest.mark.parametrize(("target_type", "media_id"), [("avatar", AVATAR), ("cover_photo", COVER)])
def test_an_image_snapshot_finds_its_owner_by_the_media_id(
    target_type: str, media_id: UUID
) -> None:
    profile = _profile()

    snapshot = _snapshot(profile, target_type, media_id)

    assert snapshot is not None
    assert (snapshot.target_type, snapshot.target_id) == (target_type, media_id)
    assert snapshot.owner_user_id == profile.user_id
    assert snapshot.title == "Photo of Aliya"
    assert snapshot.media_ids == (media_id,)
    assert snapshot.payload == {
        "kind": target_type,
        "media_id": str(media_id),
        "owner_user_id": str(profile.user_id),
        "owner_display_name": "Aliya",
    }


def test_an_avatar_id_is_not_a_cover_photo_id() -> None:
    assert _snapshot(_profile(), "cover_photo", AVATAR) is None
    assert _snapshot(_profile(), "avatar", COVER) is None


def test_an_image_nobody_uses_any_more_is_not_found() -> None:
    assert _snapshot(_profile(), "avatar", uuid4()) is None


def test_an_unknown_user_is_not_found() -> None:
    assert _snapshot(_profile(), "user", uuid4()) is None


@pytest.mark.parametrize(
    "status",
    [UserStatus.BANNED, UserStatus.DELETION_REQUESTED, UserStatus.DELETED],
)
@pytest.mark.parametrize("target_type", ["user", "avatar", "cover_photo"])
def test_a_banned_or_deleted_account_is_not_found(status: UserStatus, target_type: str) -> None:
    profile = _profile(status=status)
    target_id = {"user": profile.user_id, "avatar": AVATAR, "cover_photo": COVER}[target_type]

    assert _snapshot(profile, target_type, target_id) is None


@pytest.mark.parametrize("role", [UserRole.SUPPORT, UserRole.MODERATOR, UserRole.ADMIN])
def test_a_staff_account_is_not_found(role: UserRole) -> None:
    profile = _profile(role=role, display_name=None)

    assert _snapshot(profile, "user", profile.user_id) is None


def test_a_suspended_account_is_still_reported() -> None:
    profile = _profile(status=UserStatus.SUSPENDED)

    assert _snapshot(profile, "user", profile.user_id) is not None


def test_a_guest_finds_no_profile_target_and_nothing_is_read() -> None:
    profile = _profile()
    targets = TargetsFake(profile)

    snapshot = asyncio.run(
        UsersModerationTargetReader(targets).snapshot("user", profile.user_id, None)
    )

    assert snapshot is None
    assert targets.reads == 0


def test_a_type_of_another_owner_is_not_found() -> None:
    profile = _profile()
    targets = TargetsFake(profile)

    snapshot = asyncio.run(
        UsersModerationTargetReader(targets).snapshot("event", profile.user_id, VIEWER)
    )

    assert snapshot is None
    assert targets.reads == 0


def test_a_long_name_is_cut_to_the_title_length() -> None:
    profile = _profile(display_name="A" * 300)

    snapshot = _snapshot(profile, "avatar", AVATAR)

    assert snapshot is not None
    assert len(snapshot.title) == 200
