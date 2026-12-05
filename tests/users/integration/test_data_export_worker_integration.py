"""The export jobs run by the real worker against PostgreSQL, with the object store replaced by
an in-memory fake, so the tests need no S3 service and run in CI (users story 3-9; users.md
§2.8, §7)."""

import json
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import dependencies
from app.core.config import Settings
from app.modules.users.application.jobs import EXPIRE_DATA_EXPORTS_JOB_NAME
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserDataExportModel
from tests.error_contract import assert_error_response
from tests.integration_helpers import create_authenticated_user, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms
from tests.users.fakes import DataExportStorageFake
from tests.users.integration.test_data_export_integration import (
    _download,
    _export,
    _names,
    _request,
    _run_worker,
)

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


def _seed_ready(
    user_id: UUID, storage: DataExportStorageFake, *, link_ended_for: timedelta
) -> UUID:
    export_id = uuid4()
    key = f"exports/{user_id}/{export_id}.json"
    storage.objects[key] = (b"{}", "application/json")
    link_expires_at = datetime.now(UTC) - link_ended_for

    async def command(session: AsyncSession) -> None:
        session.add(
            UserDataExportModel(
                id=export_id,
                user_id=user_id,
                source="user",
                status="ready",
                requested_at=link_expires_at - timedelta(days=8),
                due_on=(link_expires_at - timedelta(days=7)).date(),
                ready_at=link_expires_at - timedelta(days=7),
                link_expires_at=link_expires_at,
                object_key=key,
                size_bytes=2,
                attempts=1,
            )
        )
        await session.commit()

    run_db_operation(command)
    return export_id


def test_the_worker_builds_an_export_into_the_store(
    client: TestClient, integration_settings: Settings, storage: DataExportStorageFake
) -> None:
    user = create_authenticated_user(client, integration_settings)
    export_id = _request(client, user.access_token).json()["export_id"]

    _run_worker(integration_settings)

    row = _export(export_id)
    key = f"exports/{user.id}/{export_id}.json"
    body, content_type = storage.objects[key]
    document: dict[str, Any] = json.loads(body)
    assert (row.status, row.attempts, row.object_key, row.size_bytes) == (
        "ready",
        1,
        key,
        len(body),
    )
    assert content_type == "application/json"
    # The users section plus one section per module with a bound export provider.
    assert set(document) == {"users", "events", "reports", "participations", "attendances", "chats"}
    assert document["chats"] == {"chat_messages": [], "chat_read_markers": []}
    assert document["attendances"] == {"attendance_records": [], "attendance_record_changes": []}
    assert set(document) == {
        dependencies.USERS_EXPORT_SECTION,
        *dependencies.EXPECTED_EXPORT_MODULES,
    }
    assert document["participations"] == {
        "participations": [],
        "waitlist_entries": [],
        "attendance_confirmations": [],
        "reliability_samples": [],
        "approval_only_restrictions": [],
    }
    assert set(document["users"]) == {
        "profile",
        "settings",
        "consents",
        "acknowledgments",
        "phone_status",
        "sign_in_methods",
    }
    assert str(user.id) not in json.dumps(document["users"]["profile"])
    assert _names(export_id).count("users.export.ready") == 1


def test_a_store_that_is_down_is_retried_by_the_worker_without_s3(
    client: TestClient, integration_settings: Settings, storage: DataExportStorageFake
) -> None:
    user = create_authenticated_user(client, integration_settings)
    export_id = _request(client, user.access_token).json()["export_id"]
    key = f"exports/{user.id}/{export_id}.json"
    # Only this export's write fails: a periodic tick the worker runs meanwhile (the export
    # expiry, the account deletions) may use the store too and must not take the failure.
    storage.failing_puts[key] = 1

    _run_worker(integration_settings, timeout=60.0)

    row = _export(export_id)
    assert (row.status, row.attempts) == ("ready", 2)
    assert key in storage.objects
    assert storage.failing_puts[key] == 0
    assert _names(export_id).count("job:users.build_data_export") == 2


def test_the_expiry_job_expires_what_it_can_when_one_delete_fails(
    client: TestClient, integration_settings: Settings, storage: DataExportStorageFake
) -> None:
    first = create_authenticated_user(client, integration_settings)
    second = create_authenticated_user(client, integration_settings)
    third = create_authenticated_user(client, integration_settings)
    expired = _seed_ready(first.id, storage, link_ended_for=timedelta(hours=2))
    broken = _seed_ready(second.id, storage, link_ended_for=timedelta(hours=1))
    valid = _seed_ready(third.id, storage, link_ended_for=timedelta(hours=-1))
    broken_key = f"exports/{second.id}/{broken}.json"
    storage.failing_keys.add(broken_key)

    _run_worker(integration_settings, job=EXPIRE_DATA_EXPORTS_JOB_NAME)

    assert (_export(expired).status, _export(expired).object_key) == ("expired", None)
    assert (_export(broken).status, _export(broken).object_key) == ("ready", broken_key)
    assert _export(valid).status == "ready"
    assert f"exports/{first.id}/{expired}.json" not in storage.objects
    assert broken_key in storage.objects
    assert _names(expired).count("users.export.expired") == 1
    assert _names(broken).count("users.export.expired") == 0

    # The next run, with the store healthy again, finishes the failed one.
    storage.failing_keys.clear()
    _run_worker(integration_settings, job=EXPIRE_DATA_EXPORTS_JOB_NAME)

    assert _export(broken).status == "expired"
    assert broken_key not in storage.objects
    assert _names(broken).count("users.export.expired") == 1


def test_an_export_expired_by_the_erasure_is_refused_with_410(
    client: TestClient, integration_settings: Settings, storage: DataExportStorageFake
) -> None:
    user = create_authenticated_user(client, integration_settings)
    export_id = _seed_ready(user.id, storage, link_ended_for=timedelta(hours=-1))

    async def expire_like_the_erasure(session: AsyncSession) -> None:
        await session.execute(
            update(UserDataExportModel)
            .where(UserDataExportModel.id == export_id)
            .values(status="expired", object_key=None)
        )
        await session.commit()

    run_db_operation(expire_like_the_erasure)

    response = _download(client, user.access_token, export_id)

    assert_error_response(response, status=410, error_code="DATA_EXPORT_EXPIRED")
