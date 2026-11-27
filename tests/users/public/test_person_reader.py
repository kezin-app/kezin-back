import asyncio
from collections.abc import Collection, Sequence
from uuid import UUID, uuid4

import pytest

from app.common.contracts.media import MediaImageValue
from app.modules.users.domain.entities import Person
from app.modules.users.domain.enums import UserStatus
from app.modules.users.public.person_reader import UsersPersonReader
from tests.users.fakes import MediaReaderFake


class PeopleFake:
    def __init__(self, *people: Person) -> None:
        self.people = {person.user_id: person for person in people}
        self.reads = 0
        self.queries: list[str] = []

    async def get_people(self, user_ids: Collection[UUID]) -> Sequence[Person]:
        self.reads += 1
        return [self.people[user_id] for user_id in user_ids if user_id in self.people]

    async def search_people(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[Person], int]:
        self.queries.append(query)
        return list(self.people.values())[offset : offset + limit], len(self.people)


def _person(
    *,
    status: UserStatus = UserStatus.ACTIVE,
    display_name: str | None = "Aliya",
    avatar_media_id: UUID | None = None,
    is_commercial: bool = False,
) -> Person:
    return Person(
        user_id=uuid4(),
        display_name=display_name,
        avatar_media_id=avatar_media_id,
        status=status,
        is_commercial=is_commercial,
    )


def _image(media_id: UUID) -> MediaImageValue:
    return MediaImageValue(
        media_id=media_id, url="https://media.invalid/a.jpg", alt_text=None, width=1, height=1
    )


def test_person_refs_of_no_ids_read_nothing() -> None:
    people = PeopleFake()

    assert asyncio.run(UsersPersonReader(people, MediaReaderFake()).get_person_refs([])) == {}
    assert people.reads == 0


def test_a_reference_carries_the_raw_name_avatar_and_commercial_badge() -> None:
    media_id = uuid4()
    person = _person(avatar_media_id=media_id, is_commercial=True)

    refs = asyncio.run(
        UsersPersonReader(PeopleFake(person), MediaReaderFake(_image(media_id))).get_person_refs(
            [person.user_id, uuid4()]
        )
    )

    assert list(refs) == [person.user_id]
    ref = refs[person.user_id]
    assert (ref.display_name, ref.is_deleted, ref.is_commercial) == ("Aliya", False, True)
    assert ref.avatar == _image(media_id)


def test_a_hidden_avatar_is_none() -> None:
    person = _person(avatar_media_id=uuid4())

    refs = asyncio.run(
        UsersPersonReader(PeopleFake(person), MediaReaderFake()).get_person_refs([person.user_id])
    )

    assert refs[person.user_id].avatar is None


def test_deletion_pending_and_erased_accounts_are_deleted_without_avatar() -> None:
    media_id = uuid4()
    pending = _person(status=UserStatus.DELETION_REQUESTED, avatar_media_id=media_id)
    erased = _person(status=UserStatus.DELETED, display_name=None)

    refs = asyncio.run(
        UsersPersonReader(
            PeopleFake(pending, erased), MediaReaderFake(_image(media_id))
        ).get_person_refs([pending.user_id, erased.user_id])
    )

    assert refs[pending.user_id].is_deleted is True
    assert refs[pending.user_id].avatar is None
    assert refs[pending.user_id].display_name == "Aliya"
    assert refs[erased.user_id].display_name == ""


def test_search_keeps_the_repository_order_and_total() -> None:
    first, second = _person(display_name="Aliya"), _person(display_name="Alina")

    refs, total = asyncio.run(
        UsersPersonReader(PeopleFake(first, second), MediaReaderFake()).search_by_display_name(
            "Ali", 0, 10
        )
    )

    assert [ref.user_id for ref in refs] == [first.user_id, second.user_id]
    assert total == 2


@pytest.mark.parametrize("query", ["", "   "])
def test_an_empty_query_matches_nobody(query: str) -> None:
    people = PeopleFake(_person())

    result = asyncio.run(
        UsersPersonReader(people, MediaReaderFake()).search_by_display_name(query, 0, 10)
    )

    assert result == ([], 0)
    assert people.queries == []


def test_the_query_is_trimmed() -> None:
    people = PeopleFake(_person())

    asyncio.run(UsersPersonReader(people, MediaReaderFake()).search_by_display_name(" Ali ", 0, 5))

    assert people.queries == ["Ali"]


@pytest.mark.parametrize(("offset", "limit"), [(-1, 10), (0, 0), (0, -5)])
def test_a_negative_offset_or_non_positive_limit_is_refused(offset: int, limit: int) -> None:
    people = PeopleFake(_person())

    with pytest.raises(ValueError):
        asyncio.run(
            UsersPersonReader(people, MediaReaderFake()).search_by_display_name(
                "Ali", offset, limit
            )
        )

    assert people.queries == []
