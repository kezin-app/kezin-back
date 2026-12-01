"""`MediaAttachmentService` and its repositories over PostgreSQL: every query, rollback of every
method, and the lock order under two concurrent attaches."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.common.contracts.media import MediaAlreadyClaimed, MediaNotFound, MediaNotReady
from app.modules.media.infrastructure.persistence.sqlalchemy_media_attachment_repository import (
    SqlAlchemyMediaAttachmentRepository,
)
from app.modules.media.infrastructure.persistence.sqlalchemy_models import (
    MediaAttachmentModel,
    MediaObjectModel,
)
from app.modules.media.public.attachment_service import MediaAttachmentService
from tests.media.integration.test_media_schema_integration import T0, _media

pytestmark = pytest.mark.integration

CDN = "https://cdn.example.test/bucket"


class _NoSigner:
    async def sign_get(self, object_key: str, *, ttl_seconds: int) -> str:
        return f"https://signed.example.test/{object_key}"


def _service() -> MediaAttachmentService:
    return MediaAttachmentService(
        repository_for=SqlAlchemyMediaAttachmentRepository,
        signer=_NoSigner(),  # type: ignore[arg-type]
        cdn_base_url=CDN,
        clock=lambda: T0,
    )


def _ready(owner: UUID, **overrides: object) -> MediaObjectModel:
    fields: dict[str, object] = {
        "owner_user_id": owner,
        "status": "ready",
        "object_key": f"public/avatar/{uuid4().hex}.jpg",
        "width": 40,
        "height": 30,
        "ready_at": T0,
    }
    fields.update(overrides)
    return _media(**fields)


def _run(maker: async_sessionmaker[AsyncSession], scenario: Callable[..., Awaitable[Any]]) -> Any:
    """Run `scenario(engine)` on a private engine so each test owns one event loop."""

    async def runner() -> Any:
        engine = create_async_engine(maker.kw["bind"].url, poolclass=NullPool)
        try:
            return await scenario(engine)
        finally:
            await engine.dispose()

    return asyncio.run(runner())


async def _seed(engine: Any, *rows: object) -> None:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        session.add_all(rows)
        await session.commit()


async def _active(engine: Any, media_id: UUID) -> list[MediaAttachmentModel]:
    async with AsyncSession(engine) as session:
        result = await session.execute(
            select(MediaAttachmentModel).where(
                MediaAttachmentModel.media_id == media_id,
                MediaAttachmentModel.released_at.is_(None),
            )
        )
        return list(result.scalars())


async def _retain_until(engine: Any, media_id: UUID) -> datetime | None:
    async with AsyncSession(engine) as session:
        return (
            await session.execute(
                select(MediaObjectModel.retain_until).where(MediaObjectModel.id == media_id)
            )
        ).scalar_one()


def test_attach_commits_with_the_caller_and_is_idempotent(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner, ref = uuid4(), uuid4()
    media = _ready(owner)

    async def scenario(engine: Any) -> tuple[Any, ...]:
        await _seed(engine, media)
        async with AsyncSession(engine) as session:
            values = await _service().attach(session, owner, [media.id], "avatar", "users", ref)
            again = await _service().attach(session, owner, [media.id], "avatar", "users", ref)
            await session.commit()
        return values, again, await _active(engine, media.id)

    values, again, active = _run(integration_session_maker, scenario)

    assert values == again and values[media.id].url == f"{CDN}/{media.object_key}"
    assert len(active) == 1 and (active[0].owner_module, active[0].ref_id) == ("users", ref)


def test_attach_with_a_null_ref_is_idempotent_and_several_owner_references_are_allowed(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner = uuid4()
    media = _ready(owner)

    async def scenario(engine: Any) -> list[MediaAttachmentModel]:
        await _seed(engine, media)
        async with AsyncSession(engine) as session:
            for _ in range(2):
                await _service().attach(session, owner, [media.id], "avatar", "users")
            await _service().attach(session, owner, [media.id], "avatar", "events", uuid4())
            await session.commit()
        return await _active(engine, media.id)

    active = _run(integration_session_maker, scenario)

    assert sorted(item.owner_module for item in active) == ["events", "users"]


def test_every_refusal_leaves_no_attachment(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner = uuid4()
    uploading = _media(owner_user_id=owner)
    hidden = _ready(owner, visibility="hidden")
    good = _ready(owner)

    async def scenario(engine: Any) -> list[object]:
        await _seed(engine, uploading, hidden, good)
        outcomes: list[object] = []
        for ids, user in (
            ([uploading.id], owner),
            ([hidden.id], owner),
            ([good.id], uuid4()),
            ([good.id, uuid4()], owner),
        ):
            async with AsyncSession(engine) as session:
                try:
                    await _service().attach(session, user, ids, "avatar", "users", uuid4())
                except (MediaNotReady, MediaNotFound) as error:
                    outcomes.append(type(error))
                await session.rollback()
        outcomes.append(len(await _active(engine, good.id)))
        return outcomes

    assert _run(integration_session_maker, scenario) == [
        MediaNotReady,
        MediaNotReady,
        MediaNotFound,
        MediaNotFound,
        0,
    ]


def test_report_evidence_can_be_claimed_by_one_case_only(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner = uuid4()
    media = _ready(owner, purpose="report_evidence", object_key="restricted/e")
    case_one, case_two = uuid4(), uuid4()

    async def scenario(engine: Any) -> list[object]:
        await _seed(engine, media)
        outcomes: list[object] = []
        async with AsyncSession(engine) as session:
            await _service().attach(
                session, owner, [media.id], "report_evidence", "reports", case_one
            )
            await _service().attach(
                session, owner, [media.id], "report_evidence", "reports", case_one
            )
            await session.commit()
        async with AsyncSession(engine) as session:
            try:
                await _service().attach(
                    session, owner, [media.id], "report_evidence", "reports", case_two
                )
            except MediaAlreadyClaimed:
                outcomes.append("claimed")
        outcomes.append(len(await _active(engine, media.id)))
        return outcomes

    assert _run(integration_session_maker, scenario) == ["claimed", 1]


def test_release_sets_released_at_for_the_matching_reference_only(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner, ref = uuid4(), uuid4()
    media = _ready(owner)

    async def scenario(engine: Any) -> tuple[int, int, list[str]]:
        await _seed(engine, media)
        async with AsyncSession(engine) as session:
            await _service().attach(session, owner, [media.id], "avatar", "users", ref)
            await _service().attach(session, owner, [media.id], "avatar", "events", ref)
            await session.commit()
        async with AsyncSession(engine) as session:
            service = _service()
            await service.release(session, [media.id, uuid4()], "users", uuid4())  # other ref
            await service.release(session, [media.id, uuid4()], "users", ref)
            await service.release(session, [media.id], "users", ref)  # already released
            await session.commit()
        remaining = await _active(engine, media.id)
        return len(remaining), 0, [item.owner_module for item in remaining]

    count, _, modules = _run(integration_session_maker, scenario)

    assert (count, modules) == (1, ["events"])


def test_retain_never_shortens_and_skips_unknown_ids(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner = uuid4()
    fresh, longer = _ready(owner), _ready(owner, retain_until=T0 + timedelta(days=30))
    soon, later = T0 + timedelta(days=5), T0 + timedelta(days=60)

    async def scenario(engine: Any) -> tuple[Any, ...]:
        await _seed(engine, fresh, longer)
        async with AsyncSession(engine) as session:
            await _service().retain(session, [fresh.id, longer.id, uuid4()], soon, "appeal window")
            await session.commit()
        first = (await _retain_until(engine, fresh.id), await _retain_until(engine, longer.id))
        async with AsyncSession(engine) as session:
            await _service().retain(session, [fresh.id, longer.id], later, "case retention")
            await session.commit()
        return first, (
            await _retain_until(engine, fresh.id),
            await _retain_until(engine, longer.id),
        )

    first, second = _run(integration_session_maker, scenario)

    assert first == (soon, T0 + timedelta(days=30))
    assert second == (later, later)


def test_every_method_rolls_back_with_the_callers_transaction(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner, ref = uuid4(), uuid4()
    attached, released = _ready(owner), _ready(owner)
    until = T0 + timedelta(days=9)

    async def scenario(engine: Any) -> tuple[Any, ...]:
        await _seed(engine, attached, released)
        async with AsyncSession(engine) as session:
            await _service().attach(session, owner, [released.id], "avatar", "users", ref)
            await session.commit()
        async with AsyncSession(engine) as session:
            service = _service()
            await service.attach(session, owner, [attached.id], "avatar", "users", ref)
            await service.release(session, [released.id], "users", ref)
            await service.retain(session, [attached.id], until, "rollback test")
            await session.rollback()
        return (
            len(await _active(engine, attached.id)),
            len(await _active(engine, released.id)),
            await _retain_until(engine, attached.id),
        )

    assert _run(integration_session_maker, scenario) == (0, 1, None)


def test_two_concurrent_attaches_of_overlapping_ids_do_not_deadlock(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner = uuid4()
    rows = [_ready(owner) for _ in range(4)]
    ids = [row.id for row in rows]

    async def scenario(engine: Any) -> list[int]:
        await _seed(engine, *rows)

        async def attach(order: list[UUID], ref: UUID) -> None:
            async with AsyncSession(engine) as session:
                await _service().attach(session, owner, order, "avatar", "events", ref)
                await asyncio.sleep(0.05)
                await session.commit()

        await asyncio.wait_for(
            asyncio.gather(
                attach(ids, uuid4()),
                attach(list(reversed(ids)), uuid4()),
                attach(ids[1:3], uuid4()),
            ),
            timeout=20,
        )
        return [len(await _active(engine, media_id)) for media_id in ids]

    assert _run(integration_session_maker, scenario) == [2, 3, 3, 2]


def test_has_active_attachment_ignores_released_ones(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner, ref = uuid4(), uuid4()
    media = _ready(owner)

    async def scenario(engine: Any) -> list[bool]:
        await _seed(engine, media)
        results: list[bool] = []
        async with AsyncSession(engine) as session:
            repository = SqlAlchemyMediaAttachmentRepository(session)
            results.append(await repository.has_active_attachment(media.id))
            await _service().attach(session, owner, [media.id], "avatar", "users", ref)
            results.append(await repository.has_active_attachment(media.id))
            await _service().release(session, [media.id], "users", ref)
            results.append(await repository.has_active_attachment(media.id))
            await session.commit()
        return results

    assert _run(integration_session_maker, scenario) == [False, True, False]
