"""users `ModerationTargetReader` for `user`, `avatar` and `cover_photo` (`_ports.md`; BRQ-11 S1
step 3, A7, A12; BRQ-02 A16).

The snapshot is a copy of the profile fields as the case is opened. `target_id` is the user id
for `user` and the media id for `avatar` and `cover_photo` (coordinator decision), so the image
types find their owner through the profile that currently uses the media id. A target is not
found for a guest (guests report events only), for a staff account, for a banned account and for
a deleted or deletion-pending account, with the same visibility rule as the public profile
(`public_profile_visibility`). A suspended account is still reported. The private gender is
not copied. Only users tables are read.
"""

from typing import Any
from uuid import UUID

from app.common.contracts.moderation_targets import ModerationTargetSnapshot
from app.modules.users.domain.entities import AppProfile
from app.modules.users.domain.interfaces.repositories import (
    ModerationTargetRepository,
    ProfileMediaKind,
)
from app.modules.users.domain.rules.profile_visibility import (
    ProfileVisibility,
    public_profile_visibility,
)

USER = "user"
AVATAR = "avatar"
COVER_PHOTO = "cover_photo"
TITLE_MAX_LENGTH = 200


class UsersModerationTargetReader:
    supported_types: frozenset[str] = frozenset({USER, AVATAR, COVER_PHOTO})

    def __init__(self, repository: ModerationTargetRepository) -> None:
        self._repository = repository

    async def snapshot(
        self, target_type: str, target_id: UUID, viewer_id: UUID | None
    ) -> ModerationTargetSnapshot | None:
        if viewer_id is None or target_type not in self.supported_types:
            return None
        profile = await self._find_profile(target_type, target_id)
        if profile is None:
            return None
        if public_profile_visibility(profile.role, profile.status) is not ProfileVisibility.VISIBLE:
            return None
        name = profile.display_name or ""
        if target_type == USER:
            return ModerationTargetSnapshot(
                target_type=USER,
                target_id=profile.user_id,
                owner_user_id=profile.user_id,
                title=name[:TITLE_MAX_LENGTH],
                payload=_profile_payload(profile),
                media_ids=tuple(
                    media_id
                    for media_id in (profile.avatar_media_id, profile.cover_media_id)
                    if media_id is not None
                ),
                is_removed=False,
            )
        return ModerationTargetSnapshot(
            target_type=target_type,
            target_id=target_id,
            owner_user_id=profile.user_id,
            title=f"Photo of {name}"[:TITLE_MAX_LENGTH],
            payload={
                "kind": target_type,
                "media_id": str(target_id),
                "owner_user_id": str(profile.user_id),
                "owner_display_name": name,
            },
            media_ids=(target_id,),
            is_removed=False,
        )

    async def _find_profile(self, target_type: str, target_id: UUID) -> AppProfile | None:
        if target_type == USER:
            return await self._repository.get_profile(target_id)
        kind = ProfileMediaKind.AVATAR if target_type == AVATAR else ProfileMediaKind.COVER_PHOTO
        return await self._repository.get_profile_by_media(target_id, kind)


def _profile_payload(profile: AppProfile) -> dict[str, Any]:
    return {
        "user_id": str(profile.user_id),
        "display_name": profile.display_name,
        "city_id": None if profile.city_id is None else str(profile.city_id),
        "interest_ids": [str(interest_id) for interest_id in profile.interest_ids],
        "spoken_languages": [language.value for language in profile.spoken_languages],
        "avatar_media_id": None
        if profile.avatar_media_id is None
        else str(profile.avatar_media_id),
        "cover_media_id": None if profile.cover_media_id is None else str(profile.cover_media_id),
        "is_commercial": profile.is_commercial,
        "status": profile.status.value,
        "created_at": profile.created_at.isoformat(),
    }
