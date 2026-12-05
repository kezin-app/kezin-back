"""The export projection fed by the real users export flow and worker (CAP-5; BRQ-02 S6.2,
S6.3, A12, AC14; Q-REQUESTS-2)."""

from collections.abc import Generator
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts import users_events
from app.common.events.envelope import EventEnvelope
from app.core import dependencies
from app.core.config import Settings
from app.core.outbox.models import OutboxEventModel
from app.modules.requests.application.subscribers import export_subscribers
from app.modules.requests.infrastructure.persistence.sqlalchemy_request_projection_repository import (  # noqa: E501
    SqlAlchemyRequestProjectionRepository,
)
from app.modules.users.public.account_reader import UsersAccountReader
from tests.integration_helpers import create_authenticated_user, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms
from tests.users.fakes import DataExportStorageFake
from tests.users.integration.test_data_export_integration import _headers, _request, _run_worker

pytestmark = pytest.mark.integration


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


@pytest.fixture()
def storage(monkeypatch: pytest.MonkeyPatch) -> DataExportStorageFake:
    fake = DataExportStorageFake()
    monkeypatch.setattr(dependencies, "get_worker_object_storage", lambda: fake)
    return fake


def _deliver_requested(export_id: str) -> None:
    """Hands the real `users.export.requested` row to the requests subscriber before the worker
    builds the file, so the preparing state can be read; the worker delivers it again later."""
    subscriber = next(
        s
        for s in export_subscribers(SqlAlchemyRequestProjectionRepository, UsersAccountReader)
        if s.event_name == users_events.EXPORT_REQUESTED
    )

    async def run(session: AsyncSession) -> None:
        rows = await session.execute(
            select(OutboxEventModel).where(OutboxEventModel.name == users_events.EXPORT_REQUESTED)
        )
        row = next(r for r in rows.scalars() if r.payload.get("export_id") == export_id)
        envelope = EventEnvelope(
            outbox_id=row.outbox_id,
            name=row.name,
            version=row.version,
            occurred_at=row.occurred_at,
            aggregate_type=row.aggregate_type,
            aggregate_id=row.aggregate_id,
            aggregate_seq=row.aggregate_seq,
            payload=dict(row.payload),
        )
        await subscriber.handle(envelope, session)
        await session.commit()

    run_db_operation(run)


def test_a_real_export_is_preparing_then_ready_with_download(
    client: TestClient, integration_settings: Settings, storage: DataExportStorageFake
) -> None:
    user = create_authenticated_user(client, integration_settings)
    headers = _headers(user.access_token)
    export_id = _request(client, user.access_token).json()["export_id"]

    _deliver_requested(export_id)

    assert client.get("/v1/requests/summary", headers=headers).json() == {"active_count": 1}
    active = client.get("/v1/requests", params={"group": "active"}, headers=headers).json()
    assert [(i["request_id"], i["type"], i["status_detail"]) for i in active["items"]] == [
        (export_id, "export", "preparing")
    ]
    assert active["items"][0]["deadline_at"] is not None

    _run_worker(integration_settings)

    assert client.get("/v1/requests/summary", headers=headers).json() == {"active_count": 0}
    completed = client.get("/v1/requests", params={"group": "completed"}, headers=headers).json()
    assert [i["request_id"] for i in completed["items"]] == [export_id]
    detail = client.get(f"/v1/requests/{export_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    body: dict[str, Any] = detail.json()
    assert (body["status"], body["status_detail"]) == ("done", "ready")
    assert [a["kind"] for a in body["actions"]] == ["download_export"]
    assert body["refs"]["export_id"] == export_id
    assert [e["status_detail"] for e in body["timeline"]] == ["preparing", "ready"]
    assert UUID(body["request_id"]) == UUID(export_id)
