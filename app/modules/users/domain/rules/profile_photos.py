"""The profile photo slots of a users row (BRQ-02 S9)."""

from dataclasses import replace
from typing import Final
from uuid import UUID

from app.modules.users.domain.entities import AppProfile
from app.modules.users.domain.enums import ProfilePhoto

# The `owner_module` users uses for its attachments in the media module.
MEDIA_OWNER_MODULE: Final = "users"


def current_photo_id(profile: AppProfile, photo: ProfilePhoto) -> UUID | None:
    return profile.avatar_media_id if photo is ProfilePhoto.AVATAR else profile.cover_media_id


def with_photo(profile: AppProfile, photo: ProfilePhoto, media_id: UUID | None) -> AppProfile:
    if photo is ProfilePhoto.AVATAR:
        return replace(profile, avatar_media_id=media_id)
    return replace(profile, cover_media_id=media_id)
