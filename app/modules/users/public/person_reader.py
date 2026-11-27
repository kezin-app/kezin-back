"""users `PersonReader` over the `users` table (`_ports.md`; BRQ-02 R1, S5, S7; BRQ-07 S4, R8).

`display_name` is the raw stored name (an erased row gives `""`); the API boundary renders the
localized "Deleted user" when `is_deleted`. The avatar is resolved through `MediaReader`, which
answers only ready and visible images, so a hidden avatar is `None` (BRQ-02 A16).
"""

from collections.abc import Collection, Mapping, Sequence
from uuid import UUID

from app.common.contracts.media import MediaImageValue, MediaReader
from app.common.contracts.people import PersonRefValue
from app.modules.users.domain.entities import Person
from app.modules.users.domain.interfaces.repositories import PeopleRepository
from app.modules.users.domain.rules.profile_visibility import DELETED_STATUSES


class UsersPersonReader:
    def __init__(self, people: PeopleRepository, media: MediaReader) -> None:
        self._people = people
        self._media = media

    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        """One reference per known id; unknown ids are left out."""
        if not user_ids:
            return {}
        return await self._refs(await self._people.get_people(user_ids))

    async def search_by_display_name(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[PersonRefValue], int]:
        """Active app users whose display name contains the trimmed `query`, best trigram match
        first, with the total count of matches. Only the display name is searched; an empty query
        matches nobody. A negative `offset` or a `limit` below 1 raises `ValueError`."""
        if offset < 0 or limit < 1:
            raise ValueError("offset must be >= 0 and limit >= 1")
        term = query.strip()
        if not term:
            return [], 0
        people, total = await self._people.search_people(term, offset, limit)
        refs = await self._refs(people)
        return [refs[person.user_id] for person in people], total

    async def _refs(self, people: Sequence[Person]) -> dict[UUID, PersonRefValue]:
        media_ids = {
            person.avatar_media_id for person in people if person.avatar_media_id is not None
        }
        images = await self._media.get_images(media_ids) if media_ids else {}
        return {person.user_id: _person_ref(person, images) for person in people}


def _person_ref(person: Person, images: Mapping[UUID, MediaImageValue]) -> PersonRefValue:
    is_deleted = person.status in DELETED_STATUSES
    avatar = (
        None if is_deleted or person.avatar_media_id is None else images.get(person.avatar_media_id)
    )
    return PersonRefValue(
        user_id=person.user_id,
        display_name=person.display_name or "",
        avatar=avatar,
        is_deleted=is_deleted,
        is_commercial=person.is_commercial,
    )
