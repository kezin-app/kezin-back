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


def test_the_complete_queries_lock_update_and_check_state(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    from app.modules.media.domain.entities import ProcessedImage
    from app.modules.media.domain.enums import RejectionReason

    owner = uuid4()
    first, second = _media(owner_user_id=owner), _media(owner_user_id=owner)
    image = ProcessedImage(b"abcd", "image/jpeg", 30, 20, "b" * 64)

    async def scenario() -> tuple[object, object, object, object]:
        async with integration_session_maker() as session:
            session.add_all([first, second])
            await session.commit()
        async with integration_session_maker() as session:
            repository = SqlAlchemyMediaObjectRepository(session)
            locked = await repository.get_owned_for_update(first.id, owner)
            other = await repository.get_owned_for_update(first.id, uuid4())
            await repository.mark_ready(
                first.id, image=image, object_key="public/avatar/t.jpg", ready_at=T0
            )
            await repository.mark_rejected(second.id, RejectionReason.UNREADABLE)
            # A second transition on a finished object changes nothing.
            await repository.mark_rejected(first.id, RejectionReason.TOO_LARGE)
            await repository.mark_ready(
                second.id, image=image, object_key="public/avatar/x.jpg", ready_at=T0
            )
            await session.commit()
            return (
                locked,
                other,
                await repository.get_owned(first.id, owner),
                await repository.get_owned(second.id, owner),
            )

    locked, other, ready, rejected = asyncio.run(scenario())

    assert locked is not None and other is None
    assert locked.staging_key == first.staging_key  # type: ignore[attr-defined]
    assert locked.declared_size_bytes == 1000  # type: ignore[attr-defined]
    assert (ready.status, ready.rejection_reason, ready.width, ready.height) == (  # type: ignore[attr-defined]
        MediaStatus.READY,
        None,
        30,
        20,
    )
    assert ready.object_key == "public/avatar/t.jpg"  # type: ignore[attr-defined]
    assert (rejected.status, rejected.rejection_reason, rejected.object_key) == (  # type: ignore[attr-defined]
        MediaStatus.REJECTED,
        RejectionReason.UNREADABLE,
        None,
    )


def test_alt_text_and_file_deleted_are_written_once(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    from datetime import timedelta

    media = _media()

    async def scenario() -> tuple[object, ...]:
        async with integration_session_maker() as session:
            session.add(media)
            await session.commit()
        async with integration_session_maker() as session:
            repository = SqlAlchemyMediaObjectRepository(session)
            owner = media.owner_user_id
            await repository.update_alt_text(media.id, "A description")
            first = (await repository.get_owned(media.id, owner)).alt_text  # type: ignore[union-attr]
            await repository.update_alt_text(media.id, None)
            cleared = (await repository.get_owned(media.id, owner)).alt_text  # type: ignore[union-attr]
            await repository.mark_file_deleted(media.id, T0)
            await repository.mark_file_deleted(media.id, T0 + timedelta(hours=1))  # keeps the first
            await session.commit()
            record = await repository.get_owned(media.id, owner)
            return first, cleared, record.file_deleted_at, record.retain_until  # type: ignore[union-attr]

    assert asyncio.run(scenario()) == ("A description", None, T0, None)
