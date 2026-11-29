"""The media tables over PostgreSQL: checks and the unique active-attachment index (media.md §2)."""

import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.media.infrastructure.persistence.sqlalchemy_models import (
    MediaAttachmentModel,
    MediaObjectModel,
)

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 29, 8, 0, tzinfo=UTC)


def _media(**overrides: object) -> MediaObjectModel:
    fields: dict[str, object] = {
        "id": uuid4(),
        "owner_user_id": uuid4(),
        "purpose": "avatar",
        "declared_content_type": "image/jpeg",
        "declared_size_bytes": 1000,
        "staging_key": "staging/x",
        "created_at": T0,
    }
    fields.update(overrides)
    return MediaObjectModel(**fields)


async def _insert_fails(
    maker: async_sessionmaker[AsyncSession], *rows: MediaObjectModel | MediaAttachmentModel
) -> bool:
    async with maker() as session:
        session.add_all(rows)
        try:
            await session.commit()
        except IntegrityError:
            return True
        return False


async def _seed(maker: async_sessionmaker[AsyncSession], *rows: object) -> None:
    async with maker() as session:
        session.add_all(rows)
        await session.commit()


def test_defaults_are_uploading_and_visible(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    media = _media()

    async def scenario() -> tuple[str, str]:
        async with integration_session_maker() as session:
            session.add(media)
            await session.commit()
            await session.refresh(media)
            return media.status, media.visibility

    assert asyncio.run(scenario()) == ("uploading", "visible")


@pytest.mark.parametrize(
    "overrides",
    [
        {"purpose": "banner"},
        {"status": "done"},
        {"visibility": "deleted"},
        {"rejection_reason": "other"},
        {"declared_content_type": "image/gif"},
        {"declared_size_bytes": 12 * 1024 * 1024},
        {"purpose": "report_evidence", "declared_size_bytes": 5 * 1024 * 1024 + 1},
        {"declared_size_bytes": 0},
    ],
)
def test_a_row_outside_the_contract_is_refused(
    integration_session_maker: async_sessionmaker[AsyncSession],
    overrides: dict[str, object],
) -> None:
    assert asyncio.run(_insert_fails(integration_session_maker, _media(**overrides)))


def test_report_evidence_accepts_five_megabytes(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    media = _media(purpose="report_evidence", declared_size_bytes=5 * 1024 * 1024)
    assert not asyncio.run(_insert_fails(integration_session_maker, media))


def _attachment(media_id: UUID, ref_id: UUID | None, **overrides: object) -> MediaAttachmentModel:
    fields: dict[str, object] = {
        "id": uuid4(),
        "media_id": media_id,
        "owner_module": "users",
        "ref_id": ref_id,
        "attached_at": T0,
    }
    fields.update(overrides)
    return MediaAttachmentModel(**fields)


def test_an_active_attachment_is_unique_even_with_a_null_ref(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    media = _media()
    user_ref = uuid4()
    maker = integration_session_maker

    async def scenario() -> list[bool]:
        await _seed(maker, media)
        return [
            await _insert_fails(maker, _attachment(media.id, user_ref)),
            await _insert_fails(maker, _attachment(media.id, user_ref)),
            await _insert_fails(maker, _attachment(media.id, None)),
            await _insert_fails(maker, _attachment(media.id, None)),
            # another owner reference to the same object is allowed (Q-EVENTS-12)
            await _insert_fails(maker, _attachment(media.id, uuid4(), owner_module="events")),
        ]

    assert asyncio.run(scenario()) == [False, True, False, True, False]


def test_a_released_attachment_does_not_block_a_new_one(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    media = _media()
    ref = uuid4()
    maker = integration_session_maker

    async def scenario() -> bool:
        await _seed(maker, media)
        await _seed(maker, _attachment(media.id, ref, released_at=T0))
        return await _insert_fails(maker, _attachment(media.id, ref))

    assert asyncio.run(scenario()) is False


def test_an_attachment_of_an_unknown_media_object_is_refused(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    assert asyncio.run(
        _insert_fails(integration_session_maker, _attachment(uuid4(), uuid4()))
    )


def test_an_unknown_owner_module_is_refused(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    media = _media()
    maker = integration_session_maker

    async def scenario() -> bool:
        await _seed(maker, media)
        return await _insert_fails(maker, _attachment(media.id, uuid4(), owner_module="chats"))

    assert asyncio.run(scenario()) is True
