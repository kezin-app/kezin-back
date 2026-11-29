import asyncio
import json
import logging
import threading
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter, Depends, FastAPI, Response
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import func, inspect, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.after_commit import register_after_commit
from app.common.authorization.entities import CurrentPrincipal
from app.common.exceptions.base import ForbiddenError
from app.common.idempotency.dependency import IdempotentRequest, validate_idempotency_scopes
from app.common.idempotency.entities import IdempotencyIdentity, StoredResponse
from app.common.idempotency.exceptions import IdempotencyKeyReusedError
from app.common.idempotency.hashing import compute_request_hash
from app.common.idempotency.models import IdempotencyKeyModel
from app.common.idempotency.openapi import IDEMPOTENCY_RESPONSES
from app.common.idempotency.store import IdempotencyStore, delete_for_principal
from app.core.authentication import CurrentPrincipalDep
from app.core.database import create_engine, create_session_maker, get_db
from app.core.idempotency import idempotent
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    AuthenticatedUser,
    app_profile_fields,
    auth_headers,
    create_authenticated_user,
)

pytestmark = pytest.mark.integration

HANDLERS_LOGGER = "app.common.exceptions.handlers"
DEPENDENCY_LOGGER = "app.common.idempotency.dependency"
NOTE_SCOPE = "tests_create_note"
OTHER_NOTE_SCOPE = "tests_create_other_note"
NOTE_DISPLAY_NAME = "idempotency-note"
GATE_TIMEOUT_SECONDS = 10
SECRET_NOTE_TEXT = "synthetic-private-note-text"


class NoteRequest(BaseModel):
    text: str
    pinned: bool = False
    score: float | None = None


class NoteResponse(BaseModel):
    note_id: UUID
    text: str
    execution: int
    score: float | None = None


@dataclass
class NoteUseCaseProbe:
    executions: int = 0
    mode: str = "complete_then_commit"
    hold_next: bool = False
    after_commit_runs: int = 0
    entered: threading.Event = field(default_factory=threading.Event)
    release: threading.Event = field(default_factory=threading.Event)


def _note_router(probe: NoteUseCaseProbe) -> APIRouter:
    router = APIRouter(prefix="/idempotency-tests")

    async def write_note(session: AsyncSession, principal: CurrentPrincipal) -> int:
        probe.executions += 1
        session.add(_note_row())
        await session.flush()

        async def after_commit() -> None:
            probe.after_commit_runs += 1

        register_after_commit(session, after_commit)
        return probe.executions

    async def create_note(
        note_id: UUID,
        payload: NoteRequest,
        principal: CurrentPrincipal,
        session: AsyncSession,
        idempotency: IdempotentRequest,
    ) -> Response:
        execution = await write_note(session, principal)
        note = NoteResponse(
            note_id=note_id, text=payload.text, execution=execution, score=payload.score
        )
        if probe.hold_next:
            probe.hold_next = False
            probe.entered.set()
            await asyncio.to_thread(probe.release.wait, GATE_TIMEOUT_SECONDS)
        mode = probe.mode
        if mode == "fail_before_completion":
            raise ForbiddenError()
        if mode == "commit_without_completing":
            await session.commit()
            return JSONResponse(status_code=201, content=note.model_dump(mode="json"))
        if mode == "commit_without_completing_then_raise":
            await session.commit()
            raise ForbiddenError()
        if mode == "commit_then_complete":
            await session.commit()
            return await idempotency.complete(201, note)
        if mode == "rollback_then_complete":
            await session.rollback()
            return await idempotency.complete(201, note)
        response = await idempotency.complete(201, note)
        if mode == "complete_without_commit":
            return response
        if mode == "fail_after_completion":
            raise ForbiddenError()
        await session.commit()
        if mode == "complete_commit_then_raise":
            raise ForbiddenError()
        return response

    @router.post(
        "/notes/{note_id}",
        response_model=NoteResponse,
        status_code=201,
        operation_id=NOTE_SCOPE,
        responses=IDEMPOTENCY_RESPONSES,
    )
    async def create_note_route(
        note_id: UUID,
        payload: NoteRequest,
        principal: CurrentPrincipalDep,
        session: Annotated[AsyncSession, Depends(get_db)],
        idempotency: Annotated[IdempotentRequest, Depends(idempotent(NOTE_SCOPE))],
    ) -> Response:
        return await create_note(note_id, payload, principal, session, idempotency)

    @router.post(
        "/other-notes/{note_id}",
        response_model=NoteResponse,
        status_code=201,
        operation_id=OTHER_NOTE_SCOPE,
        responses=IDEMPOTENCY_RESPONSES,
    )
    async def create_other_note_route(
        note_id: UUID,
        payload: NoteRequest,
        principal: CurrentPrincipalDep,
        session: Annotated[AsyncSession, Depends(get_db)],
        idempotency: Annotated[IdempotentRequest, Depends(idempotent(OTHER_NOTE_SCOPE))],
    ) -> Response:
        return await create_note(note_id, payload, principal, session, idempotency)

    return router


def _note_row() -> UserModel:
    """A scratch business row written in the request's transaction: a complete users row,
    marked by its display name."""
    return UserModel(
        **{**app_profile_fields(), "display_name": NOTE_DISPLAY_NAME},
        id=uuid4(),
        role="user",
        status="active",
        authorization_version=1,
        created_at=datetime.now(UTC),
    )


@dataclass(frozen=True)
class NoteApi:
    client: TestClient
    probe: NoteUseCaseProbe
    settings: Any

    def user(self) -> AuthenticatedUser:
        return create_authenticated_user(self.client, self.settings)

    def create_note(
        self,
        user: AuthenticatedUser,
        key: UUID | str | None,
        *,
        note_id: UUID,
        body: dict[str, Any] | None = None,
        raw_body: bytes | None = None,
        resource: str = "notes",
        headers: dict[str, str] | None = None,
    ) -> Any:
        request_headers = {
            **auth_headers(user.access_token),
            "Accept-Language": "en",
            "Content-Type": "application/json",
            **(headers or {}),
        }
        if key is not None:
            request_headers["Idempotency-Key"] = str(key)
        content = raw_body if raw_body is not None else json.dumps(body or {"text": "hello"})
        return self.client.post(
            f"/v1/idempotency-tests/{resource}/{note_id}",
            headers=request_headers,
            content=content,
        )


@pytest.fixture()
def note_api(integration_client: TestClient, integration_settings: Any) -> NoteApi:
    probe = NoteUseCaseProbe()
    application = integration_client.app
    assert isinstance(application, FastAPI)
    application.include_router(_note_router(probe), prefix="/v1")
    validate_idempotency_scopes(application.routes)
    return NoteApi(client=integration_client, probe=probe, settings=integration_settings)


def _run_in_database[Result](
    settings: Any,
    operation: Callable[[AsyncSession], Awaitable[Result]],
) -> Result:
    async def scenario() -> Result:
        engine = create_engine(
            settings.database_url_async,
            connect_timeout=settings.database_connect_timeout,
        )
        try:
            async with create_session_maker(engine)() as session:
                return await operation(session)
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


def _key_rows(settings: Any) -> list[IdempotencyKeyModel]:
    async def query(session: AsyncSession) -> list[IdempotencyKeyModel]:
        result = await session.execute(
            select(IdempotencyKeyModel).order_by(IdempotencyKeyModel.created_at)
        )
        return list(result.scalars())

    return _run_in_database(settings, query)


def _note_count(settings: Any) -> int:
    async def query(session: AsyncSession) -> int:
        result = await session.execute(
            select(func.count())
            .select_from(UserModel)
            .where(UserModel.display_name == NOTE_DISPLAY_NAME)
        )
        return result.scalar_one()

    return _run_in_database(settings, query)


def _insert_key_row(settings: Any, row: IdempotencyKeyModel) -> None:
    async def command(session: AsyncSession) -> None:
        session.add(row)
        await session.commit()

    _run_in_database(settings, command)


def _execute(settings: Any, statement: str) -> None:
    async def command(session: AsyncSession) -> None:
        await session.execute(text(statement))
        await session.commit()

    _run_in_database(settings, command)


def test_first_request_runs_the_use_case_once_and_stores_the_response(
    note_api: NoteApi,
) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    started_at = datetime.now(UTC)

    response = note_api.create_note(user, key, note_id=note_id)

    assert response.status_code == 201
    assert response.json() == {
        "note_id": str(note_id),
        "text": "hello",
        "execution": 1,
        "score": None,
    }
    assert note_api.probe.executions == 1
    assert _note_count(note_api.settings) == 1
    [row] = _key_rows(note_api.settings)
    assert (row.scope, row.principal_id, row.key) == (NOTE_SCOPE, user.id, key)
    assert row.state == "completed"
    assert row.response_status == 201
    assert row.response_body == response.json()
    assert row.request_hash == compute_request_hash(b'{"text":"hello"}', {"note_id": note_id})
    assert started_at <= row.created_at <= datetime.now(UTC)
    assert row.expires_at == row.created_at + timedelta(days=7)


def test_replay_returns_the_stored_response_without_running_the_use_case(
    note_api: NoteApi,
) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()

    first = note_api.create_note(user, key, note_id=note_id)
    replay = note_api.create_note(user, key, note_id=note_id)

    assert first.status_code == replay.status_code == 201
    assert first.content == replay.content
    assert first.headers["content-type"] == replay.headers["content-type"]
    assert note_api.probe.executions == 1
    assert _note_count(note_api.settings) == 1
    assert len(_key_rows(note_api.settings)) == 1


def test_same_json_in_another_key_order_and_whitespace_is_a_replay(note_api: NoteApi) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()

    first = note_api.create_note(
        user, key, note_id=note_id, raw_body=b'{"text":"hello","pinned":true}'
    )
    replay = note_api.create_note(
        user, key, note_id=note_id, raw_body=b'{\n  "pinned": true,\n  "text": "hello"\n}\n'
    )

    assert first.status_code == replay.status_code == 201
    assert first.content == replay.content
    assert note_api.probe.executions == 1


def test_key_reused_with_another_body_is_rejected_and_logged_without_the_body(
    note_api: NoteApi,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    first = note_api.create_note(user, key, note_id=note_id)

    with caplog.at_level(logging.INFO, logger=HANDLERS_LOGGER):
        reused = note_api.create_note(user, key, note_id=note_id, body={"text": SECRET_NOTE_TEXT})

    body = assert_error_response(reused, status=409, error_code="IDEMPOTENCY_KEY_REUSED")
    assert "retry_at" not in body["details"]
    assert note_api.probe.executions == 1
    [row] = _key_rows(note_api.settings)
    assert row.response_body == first.json()
    [record] = [
        record for record in caplog.records if "IDEMPOTENCY_KEY_REUSED" in record.getMessage()
    ]
    assert record.levelno == logging.WARNING
    assert NOTE_SCOPE in record.getMessage()
    assert SECRET_NOTE_TEXT not in caplog.text
    assert str(key) not in caplog.text


def test_key_reused_with_another_path_parameter_is_rejected(note_api: NoteApi) -> None:
    user = note_api.user()
    key = uuid4()
    note_api.create_note(user, key, note_id=uuid4())

    reused = note_api.create_note(user, key, note_id=uuid4())

    assert_error_response(reused, status=409, error_code="IDEMPOTENCY_KEY_REUSED")
    assert note_api.probe.executions == 1


def test_concurrent_duplicate_is_answered_while_the_first_request_is_in_flight(
    note_api: NoteApi,
) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    probe = note_api.probe
    probe.hold_next = True

    with ThreadPoolExecutor(max_workers=1) as executor:
        first_call = executor.submit(note_api.create_note, user, key, note_id=note_id)
        try:
            assert probe.entered.wait(GATE_TIMEOUT_SECONDS)
            asked_at = datetime.now(UTC)
            duplicate = note_api.create_note(user, key, note_id=note_id)
            answered_at = datetime.now(UTC)
        finally:
            probe.release.set()
        first = first_call.result(timeout=GATE_TIMEOUT_SECONDS)

    body = assert_error_response(duplicate, status=409, error_code="IDEMPOTENCY_KEY_IN_PROGRESS")
    retry_at = datetime.fromisoformat(body["details"]["retry_at"])
    assert asked_at + timedelta(seconds=2) <= retry_at <= answered_at + timedelta(seconds=2)
    assert answered_at - asked_at < timedelta(seconds=2)
    assert first.status_code == 201
    assert probe.executions == 1

    replay = note_api.create_note(user, key, note_id=note_id)

    assert replay.status_code == 201
    assert replay.content == first.content
    assert probe.executions == 1
    assert _note_count(note_api.settings) == 1


@pytest.mark.parametrize("failure", ["fail_before_completion", "fail_after_completion"])
def test_failed_request_leaves_no_key_and_a_retry_runs_the_use_case_again(
    note_api: NoteApi,
    failure: str,
) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    note_api.probe.mode = failure

    failed = note_api.create_note(user, key, note_id=note_id)

    assert_error_response(failed, status=403, error_code="FORBIDDEN")
    assert note_api.probe.executions == 1
    assert _key_rows(note_api.settings) == []
    assert _note_count(note_api.settings) == 0

    note_api.probe.mode = "complete_then_commit"
    retried = note_api.create_note(user, key, note_id=note_id)

    assert retried.status_code == 201
    assert retried.json()["execution"] == 2
    assert note_api.probe.executions == 2
    assert _note_count(note_api.settings) == 1
    [row] = _key_rows(note_api.settings)
    assert row.state == "completed"


def test_same_key_of_another_principal_is_an_independent_request(note_api: NoteApi) -> None:
    first_user, second_user = note_api.user(), note_api.user()
    key, note_id = uuid4(), uuid4()

    first = note_api.create_note(first_user, key, note_id=note_id)
    second = note_api.create_note(second_user, key, note_id=note_id)

    assert (first.json()["execution"], second.json()["execution"]) == (1, 2)
    assert {row.principal_id for row in _key_rows(note_api.settings)} == {
        first_user.id,
        second_user.id,
    }


def test_same_key_of_another_operation_is_an_independent_request(note_api: NoteApi) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()

    first = note_api.create_note(user, key, note_id=note_id)
    second = note_api.create_note(user, key, note_id=note_id, resource="other-notes")

    assert (first.json()["execution"], second.json()["execution"]) == (1, 2)
    assert {row.scope for row in _key_rows(note_api.settings)} == {NOTE_SCOPE, OTHER_NOTE_SCOPE}


@pytest.mark.parametrize("expired_state", ["completed", "in_progress"])
def test_expired_row_is_replaced_by_a_new_first_request(
    note_api: NoteApi,
    expired_state: str,
) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    created_at = datetime.now(UTC) - timedelta(days=7, seconds=1)
    is_completed = expired_state == "completed"
    _insert_key_row(
        note_api.settings,
        IdempotencyKeyModel(
            scope=NOTE_SCOPE,
            principal_id=user.id,
            key=key,
            request_hash="0" * 64,
            state=expired_state,
            response_status=200 if is_completed else None,
            response_body={"stale": True} if is_completed else None,
            created_at=created_at,
            expires_at=created_at + timedelta(days=7),
        ),
    )

    response = note_api.create_note(user, key, note_id=note_id)

    assert response.status_code == 201
    assert response.json()["execution"] == 1
    [row] = _key_rows(note_api.settings)
    assert row.state == "completed"
    assert row.response_status == 201
    assert row.response_body == response.json()
    assert row.request_hash != "0" * 64
    assert row.created_at > created_at + timedelta(days=7)
    assert row.expires_at == row.created_at + timedelta(days=7)


def test_row_that_has_not_expired_yet_still_replays(note_api: NoteApi) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    created_at = datetime.now(UTC) - timedelta(days=6, hours=23)
    _insert_key_row(
        note_api.settings,
        IdempotencyKeyModel(
            scope=NOTE_SCOPE,
            principal_id=user.id,
            key=key,
            request_hash=compute_request_hash(b'{"text":"hello"}', {"note_id": note_id}),
            state="completed",
            response_status=201,
            response_body={"stored": True},
            created_at=created_at,
            expires_at=created_at + timedelta(days=7),
        ),
    )

    response = note_api.create_note(user, key, note_id=note_id)

    assert response.status_code == 201
    assert response.json() == {"stored": True}
    assert note_api.probe.executions == 0


def test_committed_in_progress_row_is_reported_as_in_progress(note_api: NoteApi) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    created_at = datetime.now(UTC)
    _insert_key_row(
        note_api.settings,
        IdempotencyKeyModel(
            scope=NOTE_SCOPE,
            principal_id=user.id,
            key=key,
            request_hash=compute_request_hash(b'{"text":"hello"}', {"note_id": note_id}),
            state="in_progress",
            created_at=created_at,
            expires_at=created_at + timedelta(days=7),
        ),
    )

    response = note_api.create_note(user, key, note_id=note_id)

    body = assert_error_response(response, status=409, error_code="IDEMPOTENCY_KEY_IN_PROGRESS")
    assert "retry_at" in body["details"]
    assert note_api.probe.executions == 0


def test_missing_header_is_a_validation_failure_for_the_header(note_api: NoteApi) -> None:
    user = note_api.user()

    response = note_api.create_note(user, None, note_id=uuid4())

    body = assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert body["details"]["field_errors"] == [
        {"field_name": "header.Idempotency-Key", "message": "Field is required"}
    ]
    assert note_api.probe.executions == 0
    assert _key_rows(note_api.settings) == []


@pytest.mark.parametrize("key", ["not-a-uuid", "123", ""])
def test_header_that_is_not_a_uuid_is_a_validation_failure(note_api: NoteApi, key: str) -> None:
    user = note_api.user()

    response = note_api.create_note(user, key, note_id=uuid4())

    body = assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert [error["field_name"] for error in body["details"]["field_errors"]] == [
        "header.Idempotency-Key"
    ]
    assert note_api.probe.executions == 0
    assert _key_rows(note_api.settings) == []


def test_request_without_a_principal_is_rejected_before_the_key_is_used(
    note_api: NoteApi,
) -> None:
    response = note_api.client.post(
        f"/v1/idempotency-tests/notes/{uuid4()}",
        headers={"Idempotency-Key": str(uuid4())},
        json={"text": "hello"},
    )

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
    assert note_api.probe.executions == 0
    assert _key_rows(note_api.settings) == []


def test_unavailable_key_table_is_a_dependency_failure_not_a_new_key(
    note_api: NoteApi,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user = note_api.user()
    _execute(note_api.settings, "ALTER TABLE idempotency_keys RENAME TO idempotency_keys_away")
    try:
        with caplog.at_level(logging.INFO, logger=HANDLERS_LOGGER):
            response = note_api.create_note(user, uuid4(), note_id=uuid4())
    finally:
        _execute(note_api.settings, "ALTER TABLE idempotency_keys_away RENAME TO idempotency_keys")

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    assert note_api.probe.executions == 0
    assert _note_count(note_api.settings) == 0
    [record] = [
        record for record in caplog.records if "dependency_unavailable" in record.getMessage()
    ]
    assert record.levelno == logging.ERROR
    assert "dependency=postgresql" in record.getMessage()


def test_route_that_commits_without_completing_does_not_leave_a_stuck_key(
    note_api: NoteApi,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()

    with caplog.at_level(logging.INFO, logger=DEPENDENCY_LOGGER):
        note_api.probe.mode = "commit_without_completing"
        response = note_api.create_note(user, key, note_id=note_id)

    assert response.status_code == 201
    assert _key_rows(note_api.settings) == []
    [record] = [
        record
        for record in caplog.records
        if "idempotent_request_not_completed" in record.getMessage()
    ]
    assert record.levelno == logging.ERROR
    assert NOTE_SCOPE in record.getMessage()


@pytest.mark.parametrize("ordering", ["commit_then_complete", "complete_without_commit"])
def test_completed_request_is_durable_whatever_the_commit_order(
    note_api: NoteApi,
    ordering: str,
) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    note_api.probe.mode = ordering

    first = note_api.create_note(user, key, note_id=note_id)
    replay = note_api.create_note(user, key, note_id=note_id)

    assert first.status_code == replay.status_code == 201
    assert first.content == replay.content
    assert note_api.probe.executions == 1
    assert _note_count(note_api.settings) == 1
    [row] = _key_rows(note_api.settings)
    assert row.state == "completed"


def test_dependency_commit_runs_the_after_commit_callbacks(note_api: NoteApi) -> None:
    user = note_api.user()
    note_api.probe.mode = "complete_without_commit"

    response = note_api.create_note(user, uuid4(), note_id=uuid4())

    assert response.status_code == 201
    assert note_api.probe.after_commit_runs == 1
    assert _note_count(note_api.settings) == 1


def test_request_that_commits_without_completing_and_fails_leaves_no_key(
    note_api: NoteApi,
) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    note_api.probe.mode = "commit_without_completing_then_raise"

    failed = note_api.create_note(user, key, note_id=note_id)

    assert_error_response(failed, status=403, error_code="FORBIDDEN")
    assert _key_rows(note_api.settings) == []

    note_api.probe.mode = "complete_then_commit"
    retried = note_api.create_note(user, key, note_id=note_id)

    assert retried.status_code == 201
    assert retried.json()["execution"] == 2
    assert note_api.probe.executions == 2
    [row] = _key_rows(note_api.settings)
    assert row.state == "completed"


def test_request_that_fails_after_its_commit_keeps_the_key_and_replays(
    note_api: NoteApi,
) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    note_api.probe.mode = "complete_commit_then_raise"

    failed = note_api.create_note(user, key, note_id=note_id)

    assert_error_response(failed, status=403, error_code="FORBIDDEN")
    [row] = _key_rows(note_api.settings)
    assert row.state == "completed"

    replay = note_api.create_note(user, key, note_id=note_id)

    assert replay.status_code == 201
    assert replay.json() == row.response_body
    assert note_api.probe.executions == 1
    assert _note_count(note_api.settings) == 1


def test_completion_after_a_rollback_is_a_dependency_failure_and_leaves_no_key(
    note_api: NoteApi,
) -> None:
    user = note_api.user()
    note_api.probe.mode = "rollback_then_complete"

    response = note_api.create_note(user, uuid4(), note_id=uuid4())

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    assert _key_rows(note_api.settings) == []
    assert _note_count(note_api.settings) == 0


def test_abandoned_in_progress_row_is_taken_over_after_the_staleness_threshold(
    note_api: NoteApi,
) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    created_at = datetime.now(UTC) - timedelta(seconds=61)
    _insert_key_row(
        note_api.settings,
        IdempotencyKeyModel(
            scope=NOTE_SCOPE,
            principal_id=user.id,
            key=key,
            request_hash="0" * 64,
            state="in_progress",
            created_at=created_at,
            expires_at=created_at + timedelta(days=7),
        ),
    )

    response = note_api.create_note(user, key, note_id=note_id)

    assert response.status_code == 201
    assert note_api.probe.executions == 1
    [row] = _key_rows(note_api.settings)
    assert row.state == "completed"
    assert row.created_at > created_at + timedelta(seconds=60)


def test_first_response_and_replay_match_for_a_large_float(note_api: NoteApi) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    body = {"text": "hello", "score": 1.5e300}

    first = note_api.create_note(user, key, note_id=note_id, body=body)
    replay = note_api.create_note(user, key, note_id=note_id, body=body)

    assert first.status_code == replay.status_code == 201
    assert first.content == replay.content
    assert float(first.json()["score"]) == 1.5e300
    assert note_api.probe.executions == 1


def test_response_the_store_cannot_represent_is_a_server_defect(note_api: NoteApi) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()

    response = note_api.create_note(user, key, note_id=note_id, body={"text": "a\u0000b"})

    assert_error_response(response, status=500, error_code="INTERNAL_ERROR")
    assert _key_rows(note_api.settings) == []
    assert _note_count(note_api.settings) == 0


def test_uuid_path_parameter_in_another_textual_form_is_a_replay(note_api: NoteApi) -> None:
    user = note_api.user()
    key, note_id = uuid4(), uuid4()
    first = note_api.create_note(user, key, note_id=note_id)

    replay = note_api.client.post(
        f"/v1/idempotency-tests/notes/{str(note_id).upper()}",
        headers={**auth_headers(user.access_token), "Idempotency-Key": str(key)},
        json={"text": "hello"},
    )

    assert replay.status_code == 201
    assert replay.content == first.content
    assert note_api.probe.executions == 1


def test_refused_claim_keeps_the_earlier_writes_of_the_session(note_api: NoteApi) -> None:
    user = note_api.user()
    identity = IdempotencyIdentity(scope=NOTE_SCOPE, principal_id=user.id, key=uuid4())
    stored = StoredResponse(status_code=201, body={"stored": True})

    async def scenario(session: AsyncSession) -> StoredResponse:
        store = IdempotencyStore(session)
        claim = await store.begin(identity, "a" * 64)
        assert not isinstance(claim, StoredResponse)
        await store.complete(claim, stored)
        await session.commit()

        session.add(_note_row())
        await session.flush()
        replayed = await store.begin(identity, "a" * 64)
        with pytest.raises(IdempotencyKeyReusedError):
            await store.begin(identity, "b" * 64)
        await session.commit()
        assert isinstance(replayed, StoredResponse)
        return replayed

    assert _run_in_database(note_api.settings, scenario) == stored
    assert _note_count(note_api.settings) == 1


def test_lock_timeout_after_a_claim_is_the_database_default(note_api: NoteApi) -> None:
    user = note_api.user()
    identity = IdempotencyIdentity(scope=NOTE_SCOPE, principal_id=user.id, key=uuid4())
    lock_timeout = text("SELECT current_setting('lock_timeout')")

    async def scenario(session: AsyncSession) -> tuple[Any, Any, Any]:
        store = IdempotencyStore(session)
        default = await session.scalar(lock_timeout)
        await store.begin(identity, "a" * 64)
        after_claim = await session.scalar(lock_timeout)
        with pytest.raises(IdempotencyKeyReusedError):
            await store.begin(identity, "b" * 64)
        after_refusal = await session.scalar(lock_timeout)
        return default, after_claim, after_refusal

    default, after_claim, after_refusal = _run_in_database(note_api.settings, scenario)

    assert default == "0"
    assert after_claim == after_refusal == default


def test_migrated_table_has_the_contract_columns_and_primary_key(
    integration_settings: Any,
) -> None:
    def read_table(connection: Connection) -> tuple[dict[str, tuple[str, bool]], list[str]]:
        inspector = inspect(connection)
        columns = {
            column["name"]: (str(column["type"]), bool(column["nullable"]))
            for column in inspector.get_columns("idempotency_keys")
        }
        primary_key = inspector.get_pk_constraint("idempotency_keys")["constrained_columns"]
        return columns, list(primary_key)

    async def query(session: AsyncSession) -> tuple[dict[str, tuple[str, bool]], list[str]]:
        connection = await session.connection()
        return await connection.run_sync(read_table)

    columns, primary_key = _run_in_database(integration_settings, query)

    assert columns == {
        "scope": ("TEXT", False),
        "principal_id": ("UUID", False),
        "key": ("UUID", False),
        "request_hash": ("TEXT", False),
        "state": ("TEXT", False),
        "response_status": ("SMALLINT", True),
        "response_body": ("JSONB", True),
        "created_at": ("TIMESTAMP", False),
        "expires_at": ("TIMESTAMP", False),
    }
    assert primary_key == ["scope", "principal_id", "key"]


# --- delete_for_principal (account erasure; epic-1 retro 4b) ---------------------------------


def _key_row(principal_id: UUID, *, scope: str, completed: bool = True) -> IdempotencyKeyModel:
    now = datetime.now(UTC)
    return IdempotencyKeyModel(
        scope=scope,
        principal_id=principal_id,
        key=uuid4(),
        request_hash=uuid4().hex,
        state="completed" if completed else "in_progress",
        response_status=201 if completed else None,
        response_body={"title": "Synthetic"} if completed else None,
        created_at=now,
        expires_at=now + timedelta(days=7),
    )


def test_delete_for_principal_removes_every_key_of_that_principal_only(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    erased, other = uuid4(), uuid4()

    async def scenario() -> tuple[int, int, list[UUID]]:
        async with integration_session_maker() as session:
            session.add_all(
                [
                    _key_row(erased, scope="tests_create_note"),
                    _key_row(erased, scope="tests_update_note"),
                    _key_row(erased, scope="tests_remove_note", completed=False),
                    _key_row(other, scope="tests_create_note"),
                ]
            )
            await session.commit()
        async with integration_session_maker() as session:
            deleted = await delete_for_principal(session, erased)
            repeated = await delete_for_principal(session, erased)
            await session.commit()
        async with integration_session_maker() as session:
            remaining = await session.scalars(select(IdempotencyKeyModel.principal_id))
            return deleted, repeated, list(remaining)

    assert asyncio.run(scenario()) == (3, 0, [other])


def test_delete_for_principal_never_commits(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    principal = uuid4()

    async def scenario() -> tuple[int, int]:
        async with integration_session_maker() as session:
            session.add(_key_row(principal, scope="tests_create_note"))
            await session.commit()
        async with integration_session_maker() as session:
            deleted = await delete_for_principal(session, principal)
            await session.rollback()
        async with integration_session_maker() as session:
            kept = await session.scalar(select(func.count()).select_from(IdempotencyKeyModel))
            return deleted, int(kept or 0)

    assert asyncio.run(scenario()) == (1, 1)
