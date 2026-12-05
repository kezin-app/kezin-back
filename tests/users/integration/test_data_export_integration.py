"""Data export against the stack: the three operations, `users.build_data_export` and
`users.expire_data_exports` with the real worker, and a real presigned download (users story
3-9 I/O matrix; users.md §2.8, §7; BRQ-02 S6, A10, A12, R8, AC10; Q-USERS-8; D-11).

The tests that write or read the export file need the stack's S3 store and skip without it (CI
has none); they use the dedicated test bucket.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Generator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions.base import DependencyUnavailableError
from app.core import dependencies
from app.core.config import Settings
from app.core.database import SqlAlchemyUnitOfWork, create_engine, create_session_maker
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.jobs import defer_job_now
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.core.storage import WorkerObjectStorage
from app.modules.users.application.jobs import (
    EXPIRE_DATA_EXPORTS_CRON,
    EXPIRE_DATA_EXPORTS_JOB_NAME,
)
from app.modules.users.application.use_cases.request_data_export import RequestDataExportUseCase
from app.modules.users.domain.enums import UserStatus
from app.modules.users.domain.rules.data_export import BUILD_DATA_EXPORT_JOB_NAME
from app.modules.users.infrastructure.persistence.sqlalchemy_data_export_repository import (
    SqlAlchemyDataExportRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserAcknowledgmentModel,
    UserDataExportModel,
    UserModel,
)
from tests.common.test_storage_integration import _delete_object, _object_exists, _read_object
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    SEED_CITY_ID,
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
    s3_store_configured,
)
from tests.outbox_harness import OutboxHarness
from tests.reset_guards import development_s3_bucket, s3_bucket_refusal
from tests.sms_sign_in import SmsSignIn, discard_sms, restore_sms
from tests.users.fakes import WeekdayWorkingDayCalendarReader
from tests.users.integration.test_register_user_api_integration import _body, _register

pytestmark = pytest.mark.integration

ALMATY = ZoneInfo("Asia/Almaty")
EXPORTS = "/v1/users/me/data-exports"
BUILD_LOGGER = "app.modules.users.application.use_cases.build_data_export"
JOBS_LOGGER = "app.core.jobs"


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


@pytest.fixture()
def store(integration_settings: Settings) -> Generator[Settings]:
    """The settings of the test store; every export file written during the test is removed."""
    if not s3_store_configured():
        pytest.skip(
            "No S3 endpoint configured: set TEST_S3_ENDPOINT_URL (make test-all passes the local "
            "stack's store; CI has no S3 service)"
        )
    refusal = s3_bucket_refusal(integration_settings.s3_bucket, development_s3_bucket())
    if refusal is not None:
        pytest.fail(refusal)
    yield integration_settings
    for key in _query(select(UserDataExportModel.object_key)):
        if key is not None:
            asyncio.run(_delete_object(integration_settings, key))


def _query(statement: Any) -> list[Any]:
    async def run(session: AsyncSession) -> list[Any]:
        return list((await session.execute(statement)).scalars().all())

    return run_db_operation(run)


def _headers(access_token: str, language: str = "en") -> dict[str, str]:
    return {**auth_headers(access_token), "Accept-Language": language}


def _request(client: TestClient, access_token: str) -> httpx.Response:
    return client.post(EXPORTS, headers=_headers(access_token))


def _get(client: TestClient, access_token: str, export_id: Any) -> httpx.Response:
    return client.get(f"{EXPORTS}/{export_id}", headers=_headers(access_token))


def _download(client: TestClient, access_token: str, export_id: Any) -> httpx.Response:
    return client.get(f"{EXPORTS}/{export_id}/download", headers=_headers(access_token))


def _export(export_id: Any) -> UserDataExportModel:
    (row,) = _query(
        select(UserDataExportModel).where(UserDataExportModel.id == UUID(str(export_id)))
    )
    return row


def _exports_of(user_id: UUID) -> list[UserDataExportModel]:
    return _query(
        select(UserDataExportModel)
        .where(UserDataExportModel.user_id == user_id)
        .order_by(UserDataExportModel.requested_at)
    )


def _outbox(export_id: Any) -> list[tuple[str, dict[str, Any]]]:
    """The export's events and the build requests for it, in the order they were written."""
    export_id = str(export_id)

    async def read(session: AsyncSession) -> list[tuple[str, dict[str, Any]]]:
        rows = await session.execute(
            select(OutboxEventModel).order_by(OutboxEventModel.occurred_at, OutboxEventModel.name)
        )
        return [
            (row.name, dict(row.payload))
            for row in rows.scalars()
            if row.payload.get("export_id") == export_id
        ]

    return run_db_operation(read)


def _names(export_id: Any) -> list[str]:
    return [name for name, _ in _outbox(export_id)]


def _change(export_id: Any, **values: Any) -> None:
    async def command(session: AsyncSession) -> None:
        await session.execute(
            update(UserDataExportModel)
            .where(UserDataExportModel.id == UUID(str(export_id)))
            .values(**values)
        )
        await session.commit()

    run_db_operation(command)


def _seed_ready_export(
    settings: Settings, user_id: UUID, *, ready_for: timedelta, body: bytes = b'{"users": {}}'
) -> UUID:
    """A `ready` export built `ready_for` ago, with its file in the store (fixture data)."""
    export_id = uuid4()
    key = f"exports/{user_id}/{export_id}.json"

    async def store_file() -> None:
        async with WorkerObjectStorage(lambda: settings).open() as storage:
            await storage.put_object(key, body, "application/json")

    asyncio.run(store_file())
    ready_at = datetime.now(UTC) - ready_for

    async def command(session: AsyncSession) -> None:
        session.add(
            UserDataExportModel(
                id=export_id,
                user_id=user_id,
                source="user",
                status="ready",
                requested_at=ready_at - timedelta(hours=1),
                due_on=(ready_at + timedelta(days=21)).date(),
                ready_at=ready_at,
                link_expires_at=ready_at + timedelta(days=7),
                object_key=key,
                size_bytes=len(body),
                attempts=1,
            )
        )
        await session.commit()

    run_db_operation(command)
    return export_id


def _run_worker(settings: Any, *, job: str | None = None, timeout: float = 30.0) -> None:
    """Run the real worker (dispatcher, jobs and subscribers of the composition root) until
    nothing is left to do; `job` is queued first, as `make job-run` does."""

    async def scenario() -> None:
        async with OutboxHarness(
            settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            if job is not None:
                await defer_job_now(harness.runtime.job_app, harness.jobs, job)
            await harness.run_until_idle(timeout=timeout)
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())


def _weekdays_after(start: date, end: date) -> int:
    """Monday-Friday days in `(start, end]`, counted without the adapter under test."""
    return sum(
        1
        for offset in range(1, (end - start).days + 1)
        if (start + timedelta(days=offset)).weekday() < 5
    )


def _banned_user(client: TestClient, settings: Any) -> AuthenticatedUser:
    user = create_authenticated_user(client, settings, status=UserStatus.BANNED)

    async def command(session: AsyncSession) -> None:
        now = datetime.now(UTC)
        session.add(
            UserAccountHoldModel(
                hold_id=uuid4(),
                user_id=user.id,
                kind="ban",
                source="reports_action",
                source_ref=uuid4(),
                reason_code="P3",
                starts_at=now,
                created_at=now,
            )
        )
        await session.commit()

    run_db_operation(command)
    return user


# --- request ------------------------------------------------------------------------------------


def test_the_first_request_is_accepted_and_asks_for_the_build(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    before = datetime.now(UTC)

    response = _request(client, user.access_token)

    assert response.status_code == 202, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserDataExportResponse")
    assert (body["status"], body["ready_at"], body["link_expires_at"]) == ("preparing", None, None)
    requested_at = datetime.fromisoformat(body["requested_at"])
    assert before <= requested_at <= datetime.now(UTC)
    assert datetime.fromisoformat(body["next_request_available_at"]) == requested_at + timedelta(
        hours=24
    )
    due_on = date.fromisoformat(body["due_on"])
    assert _weekdays_after(requested_at.astimezone(ALMATY).date(), due_on) == 15
    assert due_on.weekday() < 5

    (row,) = _exports_of(user.id)
    assert str(row.id) == body["export_id"]
    assert (row.source, row.status, row.attempts, row.object_key, row.size_bytes) == (
        "user",
        "preparing",
        0,
        None,
        None,
    )
    assert (row.requested_at, row.due_on) == (requested_at, due_on)
    assert sorted(_outbox(row.id)) == [
        ("job:users.build_data_export", {"export_id": str(row.id)}),
        (
            "users.export.requested",
            {
                "export_id": str(row.id),
                "request_id": str(row.id),
                "user_id": str(user.id),
                "requested_at": requested_at.isoformat(),
                "due_on": due_on.isoformat(),
            },
        ),
    ]
    (lock,) = _query(
        select(OutboxEventModel.queueing_lock).where(
            OutboxEventModel.name == "job:users.build_data_export"
        )
    )
    assert lock == f"users.build_data_export:{row.id}:1"


def test_a_request_within_24_hours_returns_the_existing_export(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    first = _request(client, user.access_token).json()
    requested_at = datetime.now(UTC) - timedelta(hours=3)
    _change(first["export_id"], requested_at=requested_at)

    again = _request(client, user.access_token)

    assert again.status_code == 200, again.text
    body = again.json()
    assert_matches_contract_schema(body, "UserDataExportResponse")
    assert (body["export_id"], body["status"]) == (first["export_id"], "preparing")
    assert datetime.fromisoformat(body["next_request_available_at"]) == requested_at + timedelta(
        hours=24
    )
    assert len(_exports_of(user.id)) == 1
    assert len(_outbox(first["export_id"])) == 2


def test_a_request_after_24_hours_creates_a_new_export(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    first = _request(client, user.access_token).json()
    ready_at = datetime.now(UTC) - timedelta(hours=24, minutes=30)
    _change(
        first["export_id"],
        requested_at=datetime.now(UTC) - timedelta(hours=25),
        status="expired",
        ready_at=ready_at,
        link_expires_at=ready_at + timedelta(minutes=1),
    )

    response = _request(client, user.access_token)

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["export_id"] != first["export_id"]
    assert body["status"] == "preparing"
    assert [str(row.id) for row in _exports_of(user.id)] == [first["export_id"], body["export_id"]]
    assert sorted(_names(body["export_id"])) == [
        "job:users.build_data_export",
        "users.export.requested",
    ]


def test_another_users_export_does_not_count_for_the_24_hour_rule(
    client: TestClient, integration_settings: Any
) -> None:
    first = create_authenticated_user(client, integration_settings)
    second = create_authenticated_user(client, integration_settings)

    assert _request(client, first.access_token).status_code == 202
    assert _request(client, second.access_token).status_code == 202
    assert _request(client, first.access_token).status_code == 200


def test_two_requests_at_once_create_one_export(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)

    async def scenario() -> list[bool]:
        engine = create_engine(
            integration_settings.database_url_async,
            connect_timeout=integration_settings.database_connect_timeout,
        )
        events = build_event_registry()

        async def request() -> bool:
            async with create_session_maker(engine)() as session:
                use_case = RequestDataExportUseCase(
                    SqlAlchemyDataExportRepository(session),
                    WeekdayWorkingDayCalendarReader(),
                    OutboxStore(session, events),
                    SqlAlchemyUnitOfWork(session),
                )
                return (await use_case.execute(user.id)).is_new

        try:
            return list(await asyncio.gather(*(request() for _ in range(4))))
        finally:
            await engine.dispose()

    created = asyncio.run(scenario())

    assert sorted(created) == [False, False, False, True]
    (row,) = _exports_of(user.id)
    assert sorted(_names(row.id)) == ["job:users.build_data_export", "users.export.requested"]


def test_the_operations_need_a_session(client: TestClient) -> None:
    for response in (
        client.post(EXPORTS),
        client.get(f"{EXPORTS}/{uuid4()}"),
        client.get(f"{EXPORTS}/{uuid4()}/download"),
    ):
        assert_error_response(response, status=401, error_code="INVALID_TOKEN")


# --- status and download refusals ---------------------------------------------------------------


def test_the_owner_reads_the_status_of_the_export(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    requested = _request(client, user.access_token).json()

    response = _get(client, user.access_token, requested["export_id"])

    assert response.status_code == 200, response.text
    assert response.json() == requested
    assert_matches_contract_schema(response.json(), "UserDataExportResponse")


def test_a_preparing_export_cannot_be_downloaded(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    export_id = _request(client, user.access_token).json()["export_id"]

    response = _download(client, user.access_token, export_id)

    assert_error_response(response, status=409, error_code="DATA_EXPORT_NOT_READY")


@pytest.mark.parametrize("language", ["ru", "kk", "en"])
def test_another_users_export_and_an_unknown_one_are_not_found(
    client: TestClient, integration_settings: Any, language: str
) -> None:
    owner = create_authenticated_user(client, integration_settings)
    other = create_authenticated_user(client, integration_settings)
    export_id = _request(client, owner.access_token).json()["export_id"]
    ready_at = datetime.now(UTC)
    _change(
        export_id,
        status="ready",
        ready_at=ready_at,
        link_expires_at=ready_at + timedelta(days=7),
        object_key=f"exports/{owner.id}/{export_id}.json",
        size_bytes=2,
    )
    headers = _headers(other.access_token, language)

    responses = [
        client.get(f"{EXPORTS}/{export_id}", headers=headers),
        client.get(f"{EXPORTS}/{export_id}/download", headers=headers),
        client.get(f"{EXPORTS}/{uuid4()}", headers=headers),
        client.get(f"{EXPORTS}/{uuid4()}/download", headers=headers),
    ]

    messages = {
        assert_error_response(response, status=404, error_code="DATA_EXPORT_NOT_FOUND")["message"]
        for response in responses
    }
    assert len(messages) == 1
    assert "exports/" not in "".join(response.text for response in responses)


def test_an_export_id_that_is_not_a_uuid_is_a_validation_error(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)

    for path in (f"{EXPORTS}/not-a-uuid", f"{EXPORTS}/not-a-uuid/download"):
        response = client.get(path, headers=_headers(user.access_token))
        assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_a_link_older_than_seven_days_is_expired_before_the_job_runs(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    export_id = _request(client, user.access_token).json()["export_id"]
    ready_at = datetime.now(UTC) - timedelta(days=8)
    _change(
        export_id,
        status="ready",
        ready_at=ready_at,
        link_expires_at=ready_at + timedelta(days=7),
        object_key=f"exports/{user.id}/{export_id}.json",
        size_bytes=2,
    )

    download = _download(client, user.access_token, export_id)
    status = _get(client, user.access_token, export_id)

    assert_error_response(download, status=410, error_code="DATA_EXPORT_EXPIRED")
    assert status.status_code == 200
    assert status.json()["status"] == "expired"
    assert_matches_contract_schema(status.json(), "UserDataExportResponse")


def test_an_expired_export_cannot_be_downloaded(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    export_id = _request(client, user.access_token).json()["export_id"]
    ready_at = datetime.now(UTC) - timedelta(days=8)
    _change(
        export_id, status="expired", ready_at=ready_at, link_expires_at=ready_at + timedelta(days=7)
    )

    response = _download(client, user.access_token, export_id)

    assert_error_response(response, status=410, error_code="DATA_EXPORT_EXPIRED")


# --- build and download -------------------------------------------------------------------------


def test_an_export_is_built_by_the_worker_and_downloaded_through_its_presigned_url(
    client: TestClient, store: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    sign_in = SmsSignIn(client, store)
    registered = _register(
        client,
        _body(
            sign_in.registration_token(),
            consents={
                "c1_granted": True,
                "c5_granted": True,
                "documents": [
                    {"document_type": document_type, "version": "1.0"}
                    for document_type in (
                        "terms_of_service",
                        "privacy_policy",
                        "personal_data_consent",
                        "consent_c5_marketing",
                    )
                ],
            },
        ),
    )
    assert registered.status_code == 201, registered.text
    user_id = UUID(registered.json()["user_id"])
    access_token = registered.json()["tokens"]["access_token"]
    # Another person with data of their own: none of it may reach the file.
    other_sign_in = SmsSignIn(client, store)
    other = _register(
        client, _body(other_sign_in.registration_token(), display_name="Other Synthetic Name")
    )
    assert other.status_code == 201, other.text
    other_id = other.json()["user_id"]
    withdrawn = client.post(
        "/v1/users/me/consents",
        headers=_headers(access_token),
        json={"consent_type": "c5", "granted": False, "method": "settings", "documents": []},
    )
    assert withdrawn.status_code == 200, withdrawn.text
    acknowledged = client.post(
        "/v1/users/me/acknowledgments",
        headers=_headers(access_token),
        json={
            "type": "participant",
            "accepted": True,
            "documents": [
                {"document_type": "terms_of_service", "version": "1.0"},
                {"document_type": "community_rules", "version": "1.0"},
            ],
        },
    )
    assert acknowledged.status_code == 201, acknowledged.text

    async def fill_profile(session: AsyncSession) -> None:
        await session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(gender="female", spoken_languages=["ru", "kk"], feed_mode="non_personalized")
        )
        session.add(
            UserAcknowledgmentModel(
                id=uuid4(),
                user_id=UUID(other_id),
                type="organizer",
                documents=[{"document_type": "organizer_terms", "version": "1.0"}],
                documents_key="organizer_terms:1.0",
                accepted_at=datetime.now(UTC),
            )
        )
        await session.commit()

    run_db_operation(fill_profile)

    requested = _request(client, access_token)
    assert requested.status_code == 202, requested.text
    export_id = requested.json()["export_id"]
    before = datetime.now(UTC)

    with caplog.at_level(logging.INFO):
        _run_worker(store)

    row = _export(export_id)
    key = f"exports/{user_id}/{export_id}.json"
    assert (row.status, row.attempts, row.object_key) == ("ready", 1, key)
    assert row.ready_at is not None and before <= row.ready_at <= datetime.now(UTC)
    assert row.link_expires_at == row.ready_at + timedelta(days=7)
    stored, content_type = asyncio.run(_read_object(store, key))
    assert content_type == "application/json"
    assert row.size_bytes == len(stored)
    assert _names(export_id)[-1] == "users.export.ready"
    assert _outbox(export_id)[-1][1] == {
        "export_id": export_id,
        "request_id": export_id,
        "user_id": str(user_id),
        "ready_at": row.ready_at.isoformat(),
        "link_expires_at": row.link_expires_at.isoformat(),
    }

    status = _get(client, access_token, export_id)
    assert status.status_code == 200, status.text
    assert_matches_contract_schema(status.json(), "UserDataExportResponse")
    assert status.json()["status"] == "ready"
    assert datetime.fromisoformat(status.json()["link_expires_at"]) == row.link_expires_at

    asked_at = datetime.now(UTC)
    download = _download(client, access_token, export_id)
    assert download.status_code == 200, download.text
    body = download.json()
    assert_matches_contract_schema(body, "UserDataExportDownloadResponse")
    assert body["size_bytes"] == len(stored)
    url = urlparse(body["url"])
    assert f"{url.scheme}://{url.netloc}" == store.s3_public_endpoint_url
    assert url.path == f"/{store.s3_bucket}/{key}"
    assert parse_qs(url.query)["X-Amz-Expires"] == ["300"]
    url_expires_at = datetime.fromisoformat(body["url_expires_at"])
    assert asked_at + timedelta(seconds=299) <= url_expires_at
    assert url_expires_at <= datetime.now(UTC) + timedelta(seconds=300)

    # From the host, with nothing but the URL.
    fetched = httpx.get(body["url"])
    assert fetched.status_code == 200
    assert fetched.content == stored
    assert httpx.get(body["url"].split("?", 1)[0]).status_code == 403

    text = fetched.content.decode("utf-8")
    document = json.loads(text)
    assert sorted(document) == [
        "attendances",
        "chats",
        "events",
        "participations",
        "reports",
        "users",
    ]
    assert document["chats"] == {"chat_messages": [], "chat_read_markers": []}
    assert document["attendances"] == {"attendance_records": [], "attendance_record_changes": []}
    assert document["events"] == {"organized_events": [], "saved_events": []}
    assert document["reports"] == {"cases": [], "decisions": [], "automated_decisions": []}
    users = document["users"]
    assert set(users) == {
        "profile",
        "settings",
        "consents",
        "acknowledgments",
        "phone_status",
        "sign_in_methods",
    }
    account = _query(select(UserModel).where(UserModel.id == user_id))[0]
    assert users["profile"] == {
        "display_name": "Synthetic Person",
        "date_of_birth": account.date_of_birth.isoformat(),
        "gender": "female",
        "city_id": str(SEED_CITY_ID),
        "interest_ids": [],
        "spoken_languages": ["ru", "kk"],
        "commercial": {"is_commercial": False, "set_by": None},
        "created_at": account.created_at.isoformat(),
    }
    assert users["settings"] == {
        "interface_language": "system",
        "effective_language": account.effective_language,
        "feed_mode": "non_personalized",
    }
    # C1 and C5 of the registration share one time; the withdrawal is the latest record.
    consents = [
        (consent["consent_type"], consent["granted"], consent["method"])
        for consent in users["consents"]
    ]
    assert sorted(consents[:2]) == [("c1", True, "registration"), ("c5", True, "registration")]
    assert consents[2:] == [("c5", False, "settings")]
    c1 = next(consent for consent in users["consents"] if consent["consent_type"] == "c1")
    assert c1["documents"] == [
        {"document_type": document_type, "version": "1.0"}
        for document_type in ("terms_of_service", "privacy_policy", "personal_data_consent")
    ]
    assert [
        (acknowledgment["type"], acknowledgment["documents"])
        for acknowledgment in users["acknowledgments"]
    ] == [
        (
            "participant",
            [
                {"document_type": "terms_of_service", "version": "1.0"},
                {"document_type": "community_rules", "version": "1.0"},
            ],
        )
    ]
    assert users["phone_status"] == {"phone_verified": True, "phone_e164": sign_in.phone}
    assert users["sign_in_methods"] == ["phone"]
    # Nobody else's id, name or phone.
    for foreign in (other_id, "Other Synthetic Name", other_sign_in.phone, "organizer"):
        assert foreign not in text

    # Neither the file nor the URL is logged by the application (the test's own HTTP client
    # logs the URL it fetched).
    logs = "\n".join(
        record.getMessage() for record in caplog.records if record.name.startswith("app.")
    )
    assert f"data_export_built user_id={user_id} export_id={export_id}" in logs
    for private in ("Synthetic Person", sign_in.phone, "X-Amz-Signature", "date_of_birth"):
        assert private not in logs


class _SyntheticEventsProvider:
    module = "events"

    async def export_user_data(self, user_id: UUID) -> Mapping[str, object]:
        return {"organized": [{"title": "Synthetic walk", "participants": ["participant"]}]}


def test_a_bound_provider_writes_its_section_under_its_module(
    client: TestClient, store: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dependencies, "get_export_providers", lambda: (_SyntheticEventsProvider(),))
    monkeypatch.setattr(dependencies, "EXPECTED_EXPORT_MODULES", frozenset({"events"}))
    user = create_authenticated_user(client, store)
    export_id = _request(client, user.access_token).json()["export_id"]

    _run_worker(store)

    stored, _ = asyncio.run(_read_object(store, f"exports/{user.id}/{export_id}.json"))
    document = json.loads(stored)
    assert set(document) == {"users", "events"}
    assert document["events"] == {
        "organized": [{"title": "Synthetic walk", "participants": ["participant"]}]
    }
    assert document["users"]["profile"]["display_name"] == "Seed User"


class _StoreDownOnce:
    """The worker's store, unreachable for its first write."""

    def __init__(self, settings: Settings) -> None:
        self._worker_store = WorkerObjectStorage(lambda: settings)
        self.writes = 0

    @asynccontextmanager
    async def open(self) -> AsyncIterator[Any]:
        async with self._worker_store.open() as storage:
            self._storage = storage
            yield self

    async def put_object(self, key: str, body: bytes, content_type: str) -> None:
        self.writes += 1
        if self.writes == 1:
            raise DependencyUnavailableError("s3")
        await self._storage.put_object(key, body, content_type)

    async def delete_object(self, key: str) -> None:
        await self._storage.delete_object(key)


def test_a_store_that_is_down_costs_an_attempt_and_the_build_is_retried(
    client: TestClient,
    store: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    flaky = _StoreDownOnce(store)
    monkeypatch.setattr(dependencies, "get_worker_object_storage", lambda: flaky)
    user = create_authenticated_user(client, store)
    export_id = _request(client, user.access_token).json()["export_id"]

    async def scenario() -> tuple[str, int]:
        async with OutboxHarness(
            store,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:

            async def first_attempt_committed() -> bool:
                return _export_now(await harness.rows(_ATTEMPTS, export_id=export_id)) == 1

            await harness.run_until(first_attempt_committed)
            after_failure = (await harness.rows(_ATTEMPTS, export_id=export_id))[0]
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0
            return after_failure.status, after_failure.attempts

    with caplog.at_level(logging.INFO):
        status_after_failure, attempts_after_failure = asyncio.run(scenario())

    # The failed attempt was committed, not rolled back with the run.
    assert (status_after_failure, attempts_after_failure) == ("preparing", 1)
    row = _export(export_id)
    assert (row.status, row.attempts, flaky.writes) == ("ready", 2, 2)
    assert asyncio.run(_object_exists(store, f"exports/{user.id}/{export_id}.json"))
    assert _names(export_id).count("job:users.build_data_export") == 2
    assert _names(export_id).count("users.export.ready") == 1
    retry = _query(
        select(OutboxEventModel)
        .where(OutboxEventModel.name == "job:users.build_data_export")
        .order_by(OutboxEventModel.occurred_at.desc())
        .limit(1)
    )[0]
    assert retry.queueing_lock == f"users.build_data_export:{export_id}:2"
    assert retry.schedule_at is not None
    assert timedelta(seconds=1) < retry.schedule_at - retry.occurred_at <= timedelta(seconds=2)
    messages = [record.getMessage() for record in caplog.records]
    assert any(
        message.startswith("data_export_build_retry_scheduled ") and "attempts=1" in message
        for message in messages
    )
    # Both runs ended normally: the worker never saw a failed job.
    assert (
        len(
            [
                message
                for message in messages
                if message.startswith(f"job_succeeded job={BUILD_DATA_EXPORT_JOB_NAME} ")
            ]
        )
        == 2
    )


_ATTEMPTS = "SELECT status, attempts FROM user_data_exports WHERE id = CAST(:export_id AS uuid)"


def _export_now(rows: list[Any]) -> int:
    return int(rows[0].attempts)


def test_a_build_of_an_export_that_is_already_ready_changes_nothing(
    client: TestClient, store: Settings
) -> None:
    user = create_authenticated_user(client, store)
    export_id = _seed_ready_export(store, user.id, ready_for=timedelta(hours=1))
    before = _export(export_id)

    async def scenario() -> None:
        async with OutboxHarness(
            store,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            await harness.request_job(BUILD_DATA_EXPORT_JOB_NAME, args={"export_id": export_id})
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())

    after = _export(export_id)
    assert (after.status, after.attempts, after.ready_at, after.size_bytes) == (
        before.status,
        before.attempts,
        before.ready_at,
        before.size_bytes,
    )
    assert "users.export.ready" not in _names(export_id)


# --- expiry -------------------------------------------------------------------------------------


def test_the_expiry_job_expires_the_export_and_deletes_its_file(
    client: TestClient, store: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    user = create_authenticated_user(client, store)
    past = _seed_ready_export(store, user.id, ready_for=timedelta(days=8))
    valid = _seed_ready_export(store, user.id, ready_for=timedelta(days=6))
    past_key = f"exports/{user.id}/{past}.json"
    valid_key = f"exports/{user.id}/{valid}.json"
    assert asyncio.run(_object_exists(store, past_key))
    assert_error_response(
        _download(client, user.access_token, past), status=410, error_code="DATA_EXPORT_EXPIRED"
    )
    before = datetime.now(UTC)

    with caplog.at_level(logging.INFO):
        _run_worker(store, job=EXPIRE_DATA_EXPORTS_JOB_NAME)

    expired = _export(past)
    assert (expired.status, expired.object_key) == ("expired", None)
    assert expired.ready_at is not None and expired.link_expires_at is not None
    assert not asyncio.run(_object_exists(store, past_key))
    ((name, payload),) = _outbox(past)
    assert name == "users.export.expired"
    assert {key: payload[key] for key in ("export_id", "request_id", "user_id")} == {
        "export_id": str(past),
        "request_id": str(past),
        "user_id": str(user.id),
    }
    assert set(payload) == {"export_id", "request_id", "user_id", "at"}
    assert before - timedelta(hours=1) <= datetime.fromisoformat(payload["at"]) <= datetime.now(UTC)

    kept = _export(valid)
    assert (kept.status, kept.object_key) == ("ready", valid_key)
    assert asyncio.run(_object_exists(store, valid_key))
    assert _outbox(valid) == []
    assert _download(client, user.access_token, valid).status_code == 200
    assert_error_response(
        _download(client, user.access_token, past), status=410, error_code="DATA_EXPORT_EXPIRED"
    )
    assert _get(client, user.access_token, past).json()["status"] == "expired"
    assert any(
        record.name == JOBS_LOGGER
        and record.getMessage().startswith(f"job_succeeded job={EXPIRE_DATA_EXPORTS_JOB_NAME} ")
        for record in caplog.records
    )

    # A rerun finds nothing left.
    _run_worker(store, job=EXPIRE_DATA_EXPORTS_JOB_NAME)
    assert len(_outbox(past)) == 1


def test_the_worker_schedules_the_expiry_job_hourly(integration_settings: Any) -> None:
    from app.worker import build_runtime

    runtime = build_runtime(integration_settings)
    periodic = {
        periodic_task.task.name: periodic_task.cron
        for periodic_task in runtime.job_app.periodic_registry.periodic_tasks.values()
    }
    assert periodic[EXPIRE_DATA_EXPORTS_JOB_NAME] == EXPIRE_DATA_EXPORTS_CRON == "0 * * * *"
    assert BUILD_DATA_EXPORT_JOB_NAME not in periodic


# --- restricted session -------------------------------------------------------------------------


def test_a_banned_user_requests_and_downloads_an_export_from_the_restricted_session(
    client: TestClient, store: Settings
) -> None:
    user = _banned_user(client, store)
    assert_error_response(
        client.get("/v1/users/me/settings", headers=_headers(user.access_token)),
        status=403,
        error_code="ACCOUNT_BANNED",
    )

    requested = _request(client, user.access_token)
    assert requested.status_code == 202, requested.text
    export_id = requested.json()["export_id"]
    _run_worker(store)

    status = _get(client, user.access_token, export_id)
    download = _download(client, user.access_token, export_id)

    assert status.status_code == 200, status.text
    assert status.json()["status"] == "ready"
    assert download.status_code == 200, download.text
    fetched = httpx.get(download.json()["url"])
    assert fetched.status_code == 200
    assert json.loads(fetched.content)["users"]["profile"]["display_name"] == "Seed User"


def test_the_due_date_counts_working_days_like_the_calendar(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)

    body = _request(client, user.access_token).json()

    expected = asyncio.run(
        WeekdayWorkingDayCalendarReader().add_working_days(
            datetime.fromisoformat(body["requested_at"]), 15
        )
    ).date()
    assert date.fromisoformat(body["due_on"]) == expected
