from app.common.exceptions.base import InvalidDependencyStateError
from app.modules.users.application.dto import ProfileFactsDto, ProfileSources
from app.modules.users.application.mappers.profile_mapper import profile_stats
from app.modules.users.domain.entities import AppProfile
from app.modules.users.domain.exceptions import AppAccountMissingError


async def load_profile_facts(
    profile: AppProfile, language: str, sources: ProfileSources
) -> ProfileFactsDto:
    """Reads what other modules contribute to a profile (users.yaml; BRQ-02 S1, R2, R3, R15):
    the city and interest names in the request language, avatar and cover through `MediaReader`,
    and the figures of the events and attendances stats ports.

    A port that fails raises `DependencyUnavailableError` (503), never default figures. A stored
    city the catalog does not know, or a stats port that leaves the user out, is a dependency
    state error answered the same way. An interest the catalog no longer knows, or no longer
    lists as active, is left out.
    """
    if profile.city_id is None:
        raise AppAccountMissingError()
    city = (await sources.catalogs.get_cities([profile.city_id], language)).get(profile.city_id)
    if city is None:
        raise InvalidDependencyStateError("catalogs")
    categories = (
        await sources.catalogs.get_categories(list(profile.interest_ids), language)
        if profile.interest_ids
        else {}
    )
    media_ids = [
        media_id
        for media_id in (profile.avatar_media_id, profile.cover_media_id)
        if media_id is not None
    ]
    images = await sources.media.get_images(media_ids) if media_ids else {}
    organizer = (await sources.organizer_stats.get_stats([profile.user_id])).get(profile.user_id)
    if organizer is None:
        raise InvalidDependencyStateError("events")
    attendance = (await sources.attendance_stats.get_profile_stats([profile.user_id])).get(
        profile.user_id
    )
    if attendance is None:
        raise InvalidDependencyStateError("attendances")
    return ProfileFactsDto(
        city=city,
        interests=tuple(
            category
            for interest_id in profile.interest_ids
            if (category := categories.get(interest_id)) is not None and category.is_active
        ),
        avatar=None if profile.avatar_media_id is None else images.get(profile.avatar_media_id),
        cover=None if profile.cover_media_id is None else images.get(profile.cover_media_id),
        stats=profile_stats(organizer, attendance),
    )
