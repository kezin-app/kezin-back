"""`legal_documents.activate_due_versions` with the real worker and the real users subscriber
(legal_documents story 6-5; BRQ-14 4.6, A3; BRQ-01 A22; BRQ-10 A8, R3). No hand-written payload
and no assertion on the number of job runs. The seeded versions are restored at the end."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.jobs import defer_job_now
from app.core.outbox.models import OutboxEventModel
from app.modules.legal_documents.application.jobs import (
    ACTIVATE_DUE_VERSIONS_CRON,
    ACTIVATE_DUE_VERSIONS_JOB_NAME,
)
from app.modules.legal_documents.infrastructure.persistence.sqlalchemy_models import (
    LegalDocumentTextModel,
    LegalDocumentVersionModel,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserConsentRecordModel,
    UserModel,
)
from tests.integration_helpers import app_profile_fields
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

C5 = "consent_c5_marketing"


def _harness(settings: Any) -> OutboxHarness:
    return OutboxHarness(
        settings,
        events=build_event_registry(),
        subscribers=build_subscribers(),
        jobs=build_module_jobs(),
    )


class Seeder:
    def __init__(self, session_maker: async_sessionmaker[AsyncSession]) -> None:
        self.session_maker = session_maker

    async def announce(
        self, document_type: str, version: str, *, due: bool, reconsent: bool = True
    ) -> UUID:
        now = datetime.now(UTC)
        version_id = uuid4()
        async with self.session_maker() as session:
            session.add(
                LegalDocumentVersionModel(
                    id=version_id,
                    document_type=document_type,
                    version=version,
                    status="announced",
                    requires_reconsent=reconsent,
                    announced_at=now - timedelta(days=11),
                    effective_at=now - timedelta(minutes=1) if due else now + timedelta(days=3),
                    created_by=uuid4(),
                )
            )
            await session.flush()
            for language in ("kk", "ru"):
                session.add(
                    LegalDocumentTextModel(
                        id=uuid4(),
                        version_id=version_id,
                        language=language,
                        title=f"{version} {language}",
                        summary="s",
                        body="b",
                    )
                )
            await session.commit()
        return version_id

    async def granted_c5_user(self) -> UUID:
        user_id = uuid4()
        async with self.session_maker() as session:
            session.add(
                UserModel(
                    **app_profile_fields(),
                    id=user_id,
                    role="user",
                    status="active",
                    authorization_version=1,
                    created_at=datetime.now(UTC),
                )
            )
            await session.flush()
            session.add(
                UserConsentRecordModel(
                    id=uuid4(),
                    user_id=user_id,
                    consent_type="c5",
                    granted=True,
                    documents=[{"document_type": C5, "version": "1.0"}],
                    method="settings",
                    recorded_at=datetime.now(UTC) - timedelta(days=1),
                )
            )
            await session.commit()
        return user_id

    async def statuses(self, document_type: str) -> dict[str, str]:
        async with self.session_maker() as session:
            rows = await session.execute(
                select(LegalDocumentVersionModel.version, LegalDocumentVersionModel.status).where(
                    LegalDocumentVersionModel.document_type == document_type
                )
            )
            return {version: status for version, status in rows}

    async def c5_methods(self, user_id: UUID) -> list[tuple[bool, str]]:
        async with self.session_maker() as session:
            rows = await session.execute(
                select(UserConsentRecordModel.granted, UserConsentRecordModel.method)
                .where(
                    UserConsentRecordModel.user_id == user_id,
                    UserConsentRecordModel.consent_type == "c5",
                )
                .order_by(UserConsentRecordModel.recorded_at)
            )
            return [(granted, method) for granted, method in rows]

    async def took_effect_payloads(self, document_type: str) -> list[dict[str, Any]]:
        async with self.session_maker() as session:
            rows = await session.scalars(
                select(OutboxEventModel.payload).where(
                    OutboxEventModel.name == "legal_documents.document.took_effect",
                    OutboxEventModel.payload["document_type"].astext == document_type,
                )
            )
            return list(rows)

    async def restore_first_versions(self) -> None:
        async with self.session_maker() as session:
            added = select(LegalDocumentVersionModel.id).where(
                LegalDocumentVersionModel.version != "1.0"
            )
            await session.execute(
                delete(LegalDocumentTextModel).where(LegalDocumentTextModel.version_id.in_(added))
            )
            await session.execute(
                delete(LegalDocumentVersionModel).where(LegalDocumentVersionModel.version != "1.0")
            )
            await session.execute(
                update(LegalDocumentVersionModel)
                .where(LegalDocumentVersionModel.version == "1.0")
                .values(status="effective", superseded_at=None)
            )
            await session.commit()


def test_a_due_version_takes_effect_and_users_resets_the_c5_consent(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        try:
            user_id = await seed.granted_c5_user()
            await seed.announce(C5, "1.1", due=True)
            await seed.announce("privacy_policy", "1.1", due=False)
            async with _harness(integration_settings) as harness:
                await defer_job_now(
                    harness.runtime.job_app, harness.jobs, ACTIVATE_DUE_VERSIONS_JOB_NAME
                )
                await harness.run_until_idle()
                assert await harness.count("outbox_dead_letters") == 0

            assert await seed.statuses(C5) == {"1.0": "superseded", "1.1": "effective"}
            assert await seed.statuses("privacy_policy") == {"1.0": "effective", "1.1": "announced"}
            payloads = await seed.took_effect_payloads(C5)
            assert [
                (p["version"], p["superseded_version"], p["requires_reconsent"]) for p in payloads
            ] == [("1.1", "1.0", True)]
            assert await seed.took_effect_payloads("privacy_policy") == []
            assert (await seed.c5_methods(user_id))[-1] == (False, "text_changed")
        finally:
            await seed.restore_first_versions()

    asyncio.run(scenario())


def test_a_second_run_changes_nothing(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        try:
            await seed.announce("community_rules", "1.1", due=True, reconsent=False)
            async with _harness(integration_settings) as harness:
                for _ in range(2):
                    await defer_job_now(
                        harness.runtime.job_app, harness.jobs, ACTIVATE_DUE_VERSIONS_JOB_NAME
                    )
                    await harness.run_until_idle()

            payloads = await seed.took_effect_payloads("community_rules")
            assert len(payloads) == 1
            assert payloads[0]["requires_reconsent"] is False
            assert await seed.statuses("community_rules") == {
                "1.0": "superseded",
                "1.1": "effective",
            }
        finally:
            await seed.restore_first_versions()

    asyncio.run(scenario())


def test_a_periodic_tick_judges_due_versions_against_its_scheduled_time(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        try:
            await seed.announce("organizer_terms", "1.1", due=False)
            tick = datetime.now(UTC) - timedelta(days=30)
            async with _harness(integration_settings) as harness:
                await harness.runtime.job_app.tasks[ACTIVATE_DUE_VERSIONS_JOB_NAME].defer_async(
                    timestamp=int(tick.timestamp())
                )
                await harness.run_until_idle()
            assert (await seed.statuses("organizer_terms"))["1.1"] == "announced"
        finally:
            await seed.restore_first_versions()

    asyncio.run(scenario())


def test_the_worker_schedules_the_job_every_five_minutes(integration_settings: Any) -> None:
    from app.worker import build_runtime

    runtime = build_runtime(integration_settings)
    periodic = {
        periodic_task.task.name: periodic_task.cron
        for periodic_task in runtime.job_app.periodic_registry.periodic_tasks.values()
    }
    assert periodic[ACTIVATE_DUE_VERSIONS_JOB_NAME] == ACTIVATE_DUE_VERSIONS_CRON == "*/5 * * * *"
