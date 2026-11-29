"""`SqlAlchemyMediaObjectRepository` over PostgreSQL: both reads the read side relies on."""

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.media.domain.enums import ImagePurpose, MediaStatus, MediaVisibility
from app.modules.media.infrastructure.persistence.sqlalchemy_media_object_repository import (
    SqlAlchemyMediaObjectRepository,
)
from tests.media.integration.test_media_schema_integration import T0, _media

pytestmark = pytest.mark.integration


def test_get_owned_returns_only_the_owners_object(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner, stranger = uuid4(), uuid4()
    media = _media(
        owner_user_id=owner,
        status="ready",
        visibility="hidden",
        object_key="public/avatar/t.jpg",
        width=640,
        height=480,
        alt_text="Hello",
    )

    async def scenario() -> tuple[object, object, object]:
        async with integration_session_maker() as session:
            session.add(media)
            await session.commit()
        async with integration_session_maker() as session:
            repository = SqlAlchemyMediaObjectRepository(session)
            return (
                await repository.get_owned(media.id, owner),
                await repository.get_owned(media.id, stranger),
                await repository.get_owned(uuid4(), owner),
            )

    own, other, unknown = asyncio.run(scenario())

    assert other is None and unknown is None
    assert own is not None
    assert (own.purpose, own.status, own.visibility) == (  # type: ignore[attr-defined]
        ImagePurpose.AVATAR,
        MediaStatus.READY,
        MediaVisibility.HIDDEN,
    )
    assert (own.object_key, own.width, own.height, own.alt_text) == (  # type: ignore[attr-defined]
        "public/avatar/t.jpg",
        640,
        480,
        "Hello",
    )
    assert own.created_at == T0  # type: ignore[attr-defined]


def test_list_by_ids_returns_existing_objects_without_visibility_filtering(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    visible = _media()
    hidden = _media(visibility="hidden")

    async def scenario() -> list[object]:
        async with integration_session_maker() as session:
            session.add_all([visible, hidden])
            await session.commit()
        async with integration_session_maker() as session:
            repository = SqlAlchemyMediaObjectRepository(session)
            found = await repository.list_by_ids([visible.id, hidden.id, uuid4()])
            assert await repository.list_by_ids([]) == []
            return list(found)

    found = asyncio.run(scenario())

    assert {item.id for item in found} == {visible.id, hidden.id}  # type: ignore[attr-defined]
