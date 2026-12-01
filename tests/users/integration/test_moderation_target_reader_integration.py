"""The users `ModerationTargetReader` over PostgreSQL (`_ports.md`; BRQ-11 S1 step 3, A7)."""

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.moderation_targets import ModerationTargetSnapshot
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from app.modules.users.infrastructure.persistence.sqlalchemy_moderation_target_repository import (
    SqlAlchemyModerationTargetRepository,
)
from app.modules.users.public.moderation_target_reader import UsersModerationTargetReader
from tests.integration_helpers import app_profile_fields

pytestmark = pytest.mark.integration

VIEWER = uuid4()


async def _seed(
    session_maker: async_sessionmaker[AsyncSession],
    *,
    role: str = "user",
    status: str = "active",
    **columns: Any,
) -> UUID:
    user_id = uuid4()
    fields = (
        {"display_name": None, "date_of_birth": None, "city_id": None}
        if role != "user"
        else app_profile_fields()
    )
    async with session_maker() as session:
        session.add(
            UserModel(
                **{**fields, **columns},
                id=user_id,
                role=role,
                status=status,
                authorization_version=1,
                created_at=datetime(2026, 11, 1, 10, 0, tzinfo=UTC),
            )
        )
        await session.commit()
    return user_id


async def _snapshot(
    session_maker: async_sessionmaker[AsyncSession], target_type: str, target_id: UUID
) -> ModerationTargetSnapshot | None:
    async with session_maker() as session:
        reader = UsersModerationTargetReader(SqlAlchemyModerationTargetRepository(session))
        return await reader.snapshot(target_type, target_id, VIEWER)


def test_a_user_and_both_images_are_snapshotted_from_the_row(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    avatar, cover = uuid4(), uuid4()

    async def scenario() -> tuple[UUID, Any, Any, Any]:
        user_id = await _seed(
            integration_session_maker,
            display_name="Aliya",
            avatar_media_id=avatar,
            cover_media_id=cover,
            spoken_languages=["ru", "en"],
        )
        return (
            user_id,
            await _snapshot(integration_session_maker, "user", user_id),
            await _snapshot(integration_session_maker, "avatar", avatar),
            await _snapshot(integration_session_maker, "cover_photo", cover),
        )

    user_id, user, avatar_snapshot, cover_snapshot = asyncio.run(scenario())

    assert user is not None
    assert user.owner_user_id == user_id
    assert user.title == "Aliya"
    assert user.media_ids == (avatar, cover)
    assert user.payload["spoken_languages"] == ["ru", "en"]
    assert avatar_snapshot is not None
    assert (avatar_snapshot.target_id, avatar_snapshot.owner_user_id) == (avatar, user_id)
    assert avatar_snapshot.media_ids == (avatar,)
    assert cover_snapshot is not None
    assert (cover_snapshot.target_id, cover_snapshot.owner_user_id) == (cover, user_id)


def test_staff_banned_deleted_and_unknown_targets_are_not_found(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    avatar = uuid4()

    async def scenario() -> list[ModerationTargetSnapshot | None]:
        staff = await _seed(integration_session_maker, role="moderator")
        banned = await _seed(integration_session_maker, status="banned")
        pending = await _seed(integration_session_maker, status="deletion_requested")
        replaced = await _seed(integration_session_maker, avatar_media_id=None)
        return [
            await _snapshot(integration_session_maker, "user", staff),
            await _snapshot(integration_session_maker, "user", banned),
            await _snapshot(integration_session_maker, "user", pending),
            await _snapshot(integration_session_maker, "user", uuid4()),
            await _snapshot(integration_session_maker, "avatar", avatar),
            await _snapshot(integration_session_maker, "avatar", replaced),
        ]

    assert asyncio.run(scenario()) == [None] * 6


def test_a_replaced_avatar_is_not_found_but_the_new_one_is(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    old, new = uuid4(), uuid4()

    async def scenario() -> tuple[Any, Any]:
        await _seed(integration_session_maker, avatar_media_id=new)
        return (
            await _snapshot(integration_session_maker, "avatar", old),
            await _snapshot(integration_session_maker, "avatar", new),
        )

    gone, current = asyncio.run(scenario())

    assert gone is None
    assert current is not None
