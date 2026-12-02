"""The moderation subscribers and the `media.restrict_file` job over PostgreSQL. The reports
events have no producer yet: they are delivered with `Subscriber.handle` on a real session, with
the payloads of `_events.md`; the epic-10 producer-consumer test takes this over."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.common.events.envelope import EventEnvelope
from app.core.database import SqlAlchemyUnitOfWork
from app.core.dependencies import build_subscribers
from app.core.outbox.models import OutboxEventModel
from app.modules.media.application.jobs import restrict_file_job
from app.modules.media.infrastructure.integrations.logging_cdn_purger import LoggingCdnPurger
from app.modules.media.infrastructure.persistence.sqlalchemy_media_object_repository import (
    SqlAlchemyMediaObjectRepository,
)
from app.modules.media.infrastructure.persistence.sqlalchemy_models import (
    MediaAttachmentModel,
    MediaObjectModel,
)
from tests.media.integration.test_media_schema_integration import _media

pytestmark = pytest.mark.integration

AT = datetime(2026, 11, 29, 8, 0, tzinfo=UTC)
APPEAL = AT + timedelta(days=10)


def _ready(owner: UUID, **overrides: object) -> MediaObjectModel:
    fields: dict[str, object] = {
        "owner_user_id": owner,
        "purpose": "avatar",
        "status": "ready",
        "object_key": f"public/avatar/{uuid4().hex}.jpg",
        "stored_content_type": "image/jpeg",
        "width": 40,
        "height": 30,
        "ready_at": AT,
    }
    fields.update(overrides)
    return _media(**fields)


def _run(maker: async_sessionmaker[AsyncSession], scenario: Any) -> Any:
    async def runner() -> Any:
        engine = create_async_engine(maker.kw["bind"].url, poolclass=NullPool)
        try:
            return await scenario(engine)
        finally:
            await engine.dispose()

    return asyncio.run(runner())


def _envelope(name: str, version: int, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=AT,
        aggregate_type="moderation_action",
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=payload,
    )


def _applied(media_id: UUID, action_id: UUID, **overrides: Any) -> EventEnvelope:
    payload = {
        "action_id": str(action_id),
        "action_type": "hide_profile_photo",
        "target_type": "avatar",
        "target_id": str(media_id),
        "appeal_until": APPEAL.isoformat(),
        "occurred_at": AT.isoformat(),
        **overrides,
    }
    return _envelope("reports.moderation_action.applied", 3, payload)


def _reverted(media_id: UUID, action_id: UUID) -> EventEnvelope:
    return _envelope(
        "reports.moderation_action.reverted",
        2,
        {
            "action_id": str(uuid4()),
            "reverted_action_id": str(action_id),
            "reverted_action_type": "hide_profile_photo",
            "target_type": "avatar",
            "target_id": str(media_id),
            "occurred_at": (AT + timedelta(days=1)).isoformat(),
        },
    )


def _finalized(media_id: UUID, action_id: UUID) -> EventEnvelope:
    return _envelope(
        "reports.moderation_action.finalized",
        1,
        {
            "action_id": str(action_id),
            "action_type": "hide_profile_photo",
            "target_type": "avatar",
            "target_id": str(media_id),
        },
    )


def _subscriber(name: str) -> Any:
    return {item.name: item for item in build_subscribers()}[name]


async def _deliver(engine: Any, name: str, envelope: EventEnvelope) -> None:
    async with AsyncSession(engine) as session:
        await _subscriber(name).handle(envelope, session)
        await session.commit()


async def _seed(engine: Any, *rows: object) -> None:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        for row in rows:
            session.add(row)
            await session.flush()
        await session.commit()


async def _row(engine: Any, media_id: UUID) -> MediaObjectModel:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        return (
            await session.execute(select(MediaObjectModel).where(MediaObjectModel.id == media_id))
        ).scalar_one()


async def _outbox(engine: Any, media_id: UUID) -> list[tuple[str, dict[str, Any]]]:
    async with AsyncSession(engine) as session:
        rows = (
            await session.execute(
                select(OutboxEventModel)
                .where(OutboxEventModel.payload["media_id"].astext == str(media_id))
                .order_by(OutboxEventModel.aggregate_seq)
            )
        ).scalars()
        return [(row.name, dict(row.payload)) for row in rows]


def test_a_hide_makes_the_object_hidden_emits_once_and_requests_the_move(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    media, action = _ready(uuid4()), uuid4()

    async def scenario(engine: Any) -> tuple[Any, ...]:
        await _seed(engine, media)
        await _deliver(engine, "media.hide_on_moderation", _applied(media.id, action))
        first = await _row(engine, media.id)
        await _deliver(engine, "media.hide_on_moderation", _applied(media.id, action))  # redelivery
        events = await _outbox(engine, media.id)
        return first, events

    first, events = _run(integration_session_maker, scenario)

    assert first.visibility == "hidden" and first.hidden_by_action_id == action
    assert first.hidden_at == AT and first.retain_until == APPEAL
    assert sorted(name for name, _ in events) == ["job:media.restrict_file", "media.media.hidden"]
    by_name = dict(events)
    assert by_name["media.media.hidden"]["action_id"] == str(action)
    assert by_name["job:media.restrict_file"]["mode"] == "restrict"


def test_a_hide_never_shortens_an_existing_retention(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    longer = APPEAL + timedelta(days=100)
    media = _ready(uuid4(), retain_until=longer)

    async def scenario(engine: Any) -> Any:
        await _seed(engine, media)
        await _deliver(engine, "media.hide_on_moderation", _applied(media.id, uuid4()))
        return await _row(engine, media.id)

    assert _run(integration_session_maker, scenario).retain_until == longer


@pytest.mark.parametrize(
    "overrides",
    [
        {"target_type": "event"},
        {"action_type": "warn"},
        {"target_type": "user", "action_type": "ban"},
    ],
)
def test_other_targets_and_actions_are_ignored(
    integration_session_maker: async_sessionmaker[AsyncSession], overrides: dict[str, str]
) -> None:
    media = _ready(uuid4())

    async def scenario(engine: Any) -> tuple[Any, Any]:
        await _seed(engine, media)
        await _deliver(engine, "media.hide_on_moderation", _applied(media.id, uuid4(), **overrides))
        return await _row(engine, media.id), await _outbox(engine, media.id)

    row, events = _run(integration_session_maker, scenario)

    assert row.visibility == "visible" and events == []


def test_an_unknown_media_id_is_ignored_without_error(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario(engine: Any) -> list[Any]:
        await _deliver(engine, "media.hide_on_moderation", _applied(uuid4(), uuid4()))
        return await _outbox(engine, uuid4())

    assert _run(integration_session_maker, scenario) == []


def test_the_reversal_of_the_hiding_action_restores_and_emits_once(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    media, action = _ready(uuid4()), uuid4()

    async def scenario(engine: Any) -> tuple[Any, ...]:
        await _seed(engine, media)
        await _deliver(engine, "media.hide_on_moderation", _applied(media.id, action))
        await _deliver(engine, "media.restore_on_revert", _reverted(media.id, uuid4()))  # other
        still_hidden = await _row(engine, media.id)
        await _deliver(engine, "media.restore_on_revert", _reverted(media.id, action))
        await _deliver(engine, "media.restore_on_revert", _reverted(media.id, action))  # repeat
        return still_hidden, await _row(engine, media.id), await _outbox(engine, media.id)

    still_hidden, restored, events = _run(integration_session_maker, scenario)

    assert still_hidden.visibility == "hidden"
    assert restored.visibility == "visible"
    assert (restored.hidden_at, restored.hidden_by_action_id) == (None, None)
    assert sorted(name for name, _ in events) == [
        "job:media.restrict_file",
        "job:media.restrict_file",
        "media.media.hidden",
        "media.media.restored",
    ]
    assert sorted(payload["mode"] for name, payload in events if name.startswith("job:")) == [
        "restore",
        "restrict",
    ]


def test_finalize_removes_only_what_the_action_hid(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    media, action = _ready(uuid4()), uuid4()

    async def scenario(engine: Any) -> tuple[Any, Any]:
        await _seed(engine, media)
        await _deliver(engine, "media.hide_on_moderation", _applied(media.id, action))
        await _deliver(engine, "media.remove_on_finalize", _finalized(media.id, uuid4()))
        wrong = await _row(engine, media.id)
        await _deliver(engine, "media.remove_on_finalize", _finalized(media.id, action))
        return wrong, await _row(engine, media.id)

    wrong, removed = _run(integration_session_maker, scenario)

    assert wrong.visibility == "hidden"
    assert removed.visibility == "removed" and removed.retain_until == APPEAL


def test_a_purged_case_releases_reports_attachments_and_clears_retention(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner = uuid4()
    evidence = _ready(
        owner, purpose="report_evidence", object_key="restricted/e", retain_until=APPEAL
    )
    snapshot = _ready(owner, retain_until=APPEAL)
    untouched = _ready(owner, retain_until=APPEAL)

    def attachment(media: MediaObjectModel, module: str) -> MediaAttachmentModel:
        return MediaAttachmentModel(
            id=uuid4(), media_id=media.id, owner_module=module, ref_id=uuid4(), attached_at=AT
        )

    async def scenario(engine: Any) -> tuple[Any, ...]:
        await _seed(
            engine,
            evidence,
            snapshot,
            untouched,
            attachment(evidence, "reports"),
            attachment(snapshot, "reports"),
            attachment(snapshot, "users"),
            attachment(untouched, "reports"),
        )
        payload = {
            "case_ids": [str(uuid4())],
            "media_ids": [str(evidence.id), str(snapshot.id), str(uuid4())],
            "purged_at": AT.isoformat(),
        }
        envelope = _envelope("reports.case.purged", 1, payload)
        await _deliver(engine, "media.release_case_media", envelope)
        await _deliver(engine, "media.release_case_media", envelope)  # repeat
        async with AsyncSession(engine) as session:
            active = {
                (a.media_id, a.owner_module)
                for a in (
                    await session.execute(
                        select(MediaAttachmentModel).where(
                            MediaAttachmentModel.released_at.is_(None)
                        )
                    )
                ).scalars()
            }
        return (
            active,
            (await _row(engine, evidence.id)).retain_until,
            (await _row(engine, snapshot.id)).retain_until,
            (await _row(engine, untouched.id)).retain_until,
        )

    active, evidence_until, snapshot_until, untouched_until = _run(
        integration_session_maker, scenario
    )

    assert (evidence.id, "reports") not in active and (snapshot.id, "reports") not in active
    assert (snapshot.id, "users") in active and (untouched.id, "reports") in active
    assert (evidence_until, snapshot_until, untouched_until) == (None, None, APPEAL)


class _MemoryFiles:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = dict(objects)

    async def size_of(self, object_key: str) -> int | None:
        return len(self.objects[object_key]) if object_key in self.objects else None

    async def read(self, object_key: str, limit_bytes: int) -> bytes:
        return self.objects[object_key]

    async def write(self, object_key: str, body: bytes, content_type: str) -> None:
        self.objects[object_key] = body

    async def delete(self, object_key: str) -> None:
        self.objects.pop(object_key, None)


class _MemorySource:
    def __init__(self, files: _MemoryFiles) -> None:
        self.files = files

    @asynccontextmanager
    async def open(self) -> AsyncIterator[_MemoryFiles]:
        yield self.files


def _job(files: _MemoryFiles) -> Any:
    return restrict_file_job(
        media_for=SqlAlchemyMediaObjectRepository,
        unit_of_work_for=SqlAlchemyUnitOfWork,
        storage=_MemorySource(files),  # type: ignore[arg-type]
        purger=LoggingCdnPurger(),
        public_prefix="public",
        restricted_prefix="restricted",
    )


def test_the_restrict_file_job_moves_the_file_and_the_restore_puts_it_back(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    media, action = _ready(uuid4()), uuid4()
    files = _MemoryFiles({media.object_key: b"image-bytes"})

    async def run_job(engine: Any, mode: str) -> None:
        async with AsyncSession(engine) as session:
            await _job(files).handler(session, {"media_id": str(media.id), "mode": mode})
            await session.commit()

    async def scenario(engine: Any) -> tuple[Any, ...]:
        await _seed(engine, media)
        await _deliver(engine, "media.hide_on_moderation", _applied(media.id, action))
        await run_job(engine, "restrict")
        restricted = await _row(engine, media.id), dict(files.objects)
        await run_job(engine, "restrict")  # repeated: nothing left to move
        await _deliver(engine, "media.restore_on_revert", _reverted(media.id, action))
        await run_job(engine, "restore")
        return restricted, await _row(engine, media.id), dict(files.objects)

    (hidden_row, hidden_files), restored_row, restored_files = _run(
        integration_session_maker, scenario
    )

    assert hidden_row.object_key == f"restricted/{media.id}"
    assert hidden_files == {f"restricted/{media.id}": b"image-bytes"}
    assert restored_row.visibility == "visible"
    assert restored_row.object_key.startswith("public/avatar/")
    assert restored_row.object_key != media.object_key
    assert restored_files == {restored_row.object_key: b"image-bytes"}


def test_the_job_rereads_the_visibility_when_it_fires(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    media, action = _ready(uuid4()), uuid4()
    files = _MemoryFiles({media.object_key: b"x"})

    async def scenario(engine: Any) -> tuple[Any, dict[str, bytes]]:
        await _seed(engine, media)
        await _deliver(engine, "media.hide_on_moderation", _applied(media.id, action))
        await _deliver(engine, "media.restore_on_revert", _reverted(media.id, action))
        async with AsyncSession(engine) as session:  # the stale restrict request fires late
            await _job(files).handler(session, {"media_id": str(media.id), "mode": "restrict"})
            await session.commit()
        return await _row(engine, media.id), dict(files.objects)

    row, objects = _run(integration_session_maker, scenario)

    assert row.object_key == media.object_key and objects == {media.object_key: b"x"}
