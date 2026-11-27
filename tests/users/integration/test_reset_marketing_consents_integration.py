"""`users.reset_marketing_consents` with the real worker (users story 3-6 I/O matrix "C5 text
changed"; BRQ-10 A8; users.md §2.2, §6.2).

`legal_documents.document.took_effect` v1 is emitted through the platform test helper, because
legal_documents does not exist yet; the subscriber and the registries are the ones the worker
composes in `app/core/dependencies.py`.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.legal_documents import DOCUMENT_TOOK_EFFECT, DOCUMENT_TOOK_EFFECT_VERSION
from app.common.events.envelope import EventEnvelope
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.jobs import ProcrastinateJobDeferrer
from app.core.outbox.delivery import DeliveryOutcome, EventDelivery
from app.core.outbox.models import OutboxEventModel
from app.modules.users.application.subscribers import RESET_MARKETING_CONSENTS_SUBSCRIBER
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserConsentRecordModel,
    UserModel,
)
from tests.integration_helpers import (
    app_profile_fields,
    auth_headers,
    create_authenticated_user,
)
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

GRANTED_AT = datetime.now(UTC) - timedelta(days=1)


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

    async def user(self) -> UUID:
        user_id = uuid4()
        async with self.session_maker() as session:
            session.add(
                UserModel(
                    **app_profile_fields(),
                    id=user_id,
                    email=f"{user_id.hex}@seed.invalid",
                    role="user",
                    status="active",
                    authorization_version=1,
                    is_verified=True,
                    created_at=datetime.now(UTC),
                )
            )
            await session.commit()
        return user_id

    async def c5(
        self,
        user_id: UUID,
        *,
        granted: bool = True,
        version: str = "1.0",
        at: datetime = GRANTED_AT,
    ) -> None:
        async with self.session_maker() as session:
            session.add(
                UserConsentRecordModel(
                    id=uuid4(),
                    user_id=user_id,
                    consent_type="c5",
                    granted=granted,
                    documents=(
                        [{"document_type": "consent_c5_marketing", "version": version}]
                        if granted
                        else []
                    ),
                    method="settings",
                    recorded_at=at,
                )
            )
            await session.commit()

    async def c5_rows(self, user_id: UUID) -> list[tuple[bool, str, Any]]:
        async with self.session_maker() as session:
            rows = await session.execute(
                select(UserConsentRecordModel)
                .where(
                    UserConsentRecordModel.user_id == user_id,
                    UserConsentRecordModel.consent_type == "c5",
                )
                .order_by(UserConsentRecordModel.recorded_at)
            )
            return [(row.granted, row.method, row.documents) for row in rows.scalars()]

    async def consent_events(self, user_id: UUID) -> list[dict[str, Any]]:
        async with self.session_maker() as session:
            rows = await session.execute(
                select(OutboxEventModel.payload).where(
                    OutboxEventModel.name == "users.consent.changed",
                    OutboxEventModel.payload["user_id"].astext == str(user_id),
                )
            )
            return list(rows.scalars())


async def _took_effect(
    harness: OutboxHarness,
    *,
    document_type: str = "consent_c5_marketing",
    version: str = "1.1",
    requires_reconsent: bool = True,
) -> EventEnvelope:
    version_id = uuid4()
    return await harness.emit(
        version_id,
        name=DOCUMENT_TOOK_EFFECT,
        version=DOCUMENT_TOOK_EFFECT_VERSION,
        payload={
            "version_id": version_id,
            "document_type": document_type,
            "version": version,
            "requires_reconsent": requires_reconsent,
            "effective_at": datetime.now(UTC),
            "superseded_version": "1.0",
        },
    )


async def _inbox(harness: OutboxHarness, outbox_id: UUID) -> int:
    return int(
        await harness.scalar(
            "SELECT count(*) FROM event_inbox WHERE subscriber = :s AND outbox_id = :o",
            s=RESET_MARKETING_CONSENTS_SUBSCRIBER,
            o=outbox_id,
        )
    )


TEXT_CHANGED_ROW = (
    False,
    "text_changed",
    [{"document_type": "consent_c5_marketing", "version": "1.1"}],
)


def test_a_c5_text_change_closes_granted_c5_and_shows_the_notice_once(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)
    user = create_authenticated_user(integration_client, integration_settings)

    async def scenario() -> None:
        withdrawn = await seed.user()
        await seed.c5(user.id)
        await seed.c5(withdrawn)
        await seed.c5(withdrawn, granted=False, at=GRANTED_AT + timedelta(minutes=1))
        async with _harness(integration_settings) as harness:
            await _took_effect(harness)
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

        assert (await seed.c5_rows(user.id))[-1] == TEXT_CHANGED_ROW
        assert len(await seed.c5_rows(withdrawn)) == 2
        events = await seed.consent_events(user.id)
        assert [(event["consent_type"], event["granted"], event["method"]) for event in events] == [
            ("c5", False, "text_changed")
        ]
        assert await seed.consent_events(withdrawn) == []

    asyncio.run(scenario())

    headers = auth_headers(user.access_token)
    first = integration_client.get("/v1/users/me/consents", headers=headers).json()
    second = integration_client.get("/v1/users/me/consents", headers=headers).json()

    assert (first["c5"]["granted"], first["c5"]["method"]) == (False, "text_changed")
    assert first["c5"]["reset_due_to_text_change"] is True
    assert second["c5"]["reset_due_to_text_change"] is False


def test_a_redelivered_event_and_a_regrant_on_the_new_text_are_left_alone(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        reset, regranted, later = await seed.user(), await seed.user(), await seed.user()
        await seed.c5(reset)
        await seed.c5(regranted)
        async with _harness(integration_settings) as harness:
            event = await _took_effect(harness)
            await harness.run_until_idle()
            assert (await seed.c5_rows(regranted))[-1] == TEXT_CHANGED_ROW

            # Rows written after the first effect show whether the effect runs again.
            await seed.c5(regranted, version="1.1", at=datetime.now(UTC))
            await seed.c5(later, at=datetime.now(UTC))
            async with harness.pool.connection() as connection:
                await ProcrastinateJobDeferrer(harness.runtime.job_app).defer_delivery(
                    connection,
                    subscriber=RESET_MARKETING_CONSENTS_SUBSCRIBER,
                    outbox_id=event.outbox_id,
                    event_name=event.name,
                    aggregate_id=event.aggregate_id,
                )
            await harness.run_until_idle()
            outcome = await EventDelivery(harness.session_maker, harness.subscribers).deliver(
                subscriber=RESET_MARKETING_CONSENTS_SUBSCRIBER,
                outbox_id=event.outbox_id,
                event_name=event.name,
                previous_attempts=0,
            )

            assert outcome is DeliveryOutcome.DUPLICATE
            assert [row[1] for row in await seed.c5_rows(later)] == ["settings"]
            assert await _inbox(harness, event.outbox_id) == 1
            assert await harness.count("outbox_dead_letters") == 0

            # A second event of the same version (not a redelivery) still leaves the grant
            # on the new text alone.
            await _took_effect(harness)
            await harness.run_until_idle()

        assert [row[1] for row in await seed.c5_rows(reset)] == ["settings", "text_changed"]
        assert (await seed.c5_rows(regranted))[-1] == (
            True,
            "settings",
            [{"document_type": "consent_c5_marketing", "version": "1.1"}],
        )
        assert len(await seed.consent_events(regranted)) == 1
        # `later` was granted on the old text after the first delivery: the redelivery did not
        # touch it; the second, separate event closed it.
        assert [row[1] for row in await seed.c5_rows(later)] == ["settings", "text_changed"]
        assert (await seed.c5_rows(later))[-1] == TEXT_CHANGED_ROW

    asyncio.run(scenario())


def test_other_documents_and_changes_without_reconsent_change_nothing(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        user_id = await seed.user()
        await seed.c5(user_id)
        async with _harness(integration_settings) as harness:
            await _took_effect(harness, requires_reconsent=False)
            await _took_effect(harness, document_type="privacy_policy")
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0
        assert [row[0] for row in await seed.c5_rows(user_id)] == [True]

    asyncio.run(scenario())
