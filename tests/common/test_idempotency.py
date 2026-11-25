import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi import APIRouter, Depends, FastAPI, Form
from fastapi.testclient import TestClient

from app.common.authorization.entities import CurrentPrincipal
from app.common.authorization.enums import UserRole
from app.common.exceptions.base import InvalidDependencyStateError
from app.common.idempotency.completion import IdempotencyCompletion, IdempotencyUsageError
from app.common.idempotency.dependency import (
    IdempotentRequest,
    idempotency_dependency,
    validate_idempotency_scopes,
)
from app.common.idempotency.entities import (
    IdempotencyClaim,
    IdempotencyIdentity,
    IdempotencyRecord,
    IdempotencyState,
    StoredResponse,
)
from app.common.idempotency.exceptions import (
    IdempotencyKeyInProgressError,
    IdempotencyKeyReusedError,
)
from app.common.idempotency.hashing import compute_request_hash
from app.common.idempotency.openapi import IDEMPOTENCY_RESPONSES
from app.common.idempotency.responses import stored_http_response
from app.common.idempotency.store import expiry_of, resolve_existing

SCOPE = "tests_create_note"
NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
REQUEST_HASH = "a" * 64
OTHER_REQUEST_HASH = "b" * 64


def _record(
    *,
    request_hash: str = REQUEST_HASH,
    state: str = IdempotencyState.COMPLETED.value,
    response_status: int | None = 201,
    response_body: Any = None,
) -> IdempotencyRecord:
    return IdempotencyRecord(
        request_hash=request_hash,
        state=state,
        response_status=response_status,
        response_body=response_body,
    )


def _resolve(record: IdempotencyRecord) -> StoredResponse:
    return resolve_existing(record, scope=SCOPE, request_hash=REQUEST_HASH, now=NOW)


class RecordingStore:
    def __init__(self) -> None:
        self.completed: list[StoredResponse] = []

    async def complete(self, claim: IdempotencyClaim, response: StoredResponse) -> StoredResponse:
        self.completed.append(response)
        return response


def _idempotent_request(store: RecordingStore) -> IdempotentRequest:
    claim = IdempotencyClaim(
        identity=IdempotencyIdentity(scope=SCOPE, principal_id=uuid4(), key=uuid4()),
        created_at=NOW,
    )
    return IdempotentRequest(store, claim)  # type: ignore[arg-type]


def test_hash_ignores_key_order_and_whitespace_of_the_json_body() -> None:
    compact = b'{"text":"hello","tags":["a","b"],"nested":{"x":1,"y":2}}'
    spaced = b'{\n  "nested": {"y": 2, "x": 1},\n  "tags": ["a", "b"],\n  "text": "hello"\n}\n'

    assert compute_request_hash(compact, {}) == compute_request_hash(spaced, {})


def test_hash_is_a_sha256_hex_digest() -> None:
    request_hash = compute_request_hash(b'{"text":"hello"}', {"note_id": "1"})

    assert len(request_hash) == 64
    assert set(request_hash) <= set("0123456789abcdef")


@pytest.mark.parametrize(
    "other_body",
    [
        b'{"text":"other"}',
        b'{"text":"hello","extra":null}',
        b'{"text":["hello"]}',
        b'{"tags":["b","a"],"text":"hello"}',
        b"",
    ],
)
def test_hash_changes_with_the_body_content(other_body: bytes) -> None:
    body = b'{"text":"hello","tags":["a","b"]}' if b"tags" in other_body else b'{"text":"hello"}'

    assert compute_request_hash(body, {}) != compute_request_hash(other_body, {})


def test_hash_changes_with_the_path_parameters() -> None:
    body = b'{"text":"hello"}'
    first_id, second_id = uuid4(), uuid4()

    assert compute_request_hash(body, {"event_id": first_id}) != compute_request_hash(
        body, {"event_id": second_id}
    )
    assert compute_request_hash(body, {"event_id": first_id}) == compute_request_hash(
        body, {"event_id": str(first_id)}
    )
    assert compute_request_hash(body, {"event_id": first_id}) != compute_request_hash(
        body, {"chat_id": first_id}
    )


def test_hash_does_not_mix_up_the_body_and_the_path_parameters() -> None:
    assert compute_request_hash(b'{"note_id":"1"}', {}) != compute_request_hash(
        b"", {"note_id": "1"}
    )


def test_hash_treats_an_empty_body_and_blank_bytes_alike() -> None:
    assert compute_request_hash(b"", {}) == compute_request_hash(b"  \n", {})


def test_hash_of_a_non_json_body_is_stable_and_depends_on_its_bytes() -> None:
    assert compute_request_hash(b"not json", {}) == compute_request_hash(b"not json", {})
    assert compute_request_hash(b"not json", {}) != compute_request_hash(b"not  json", {})
    assert compute_request_hash(b"not json", {}) != compute_request_hash(b"", {})


def test_completed_row_with_the_same_hash_replays_the_stored_response() -> None:
    stored = _resolve(_record(response_status=201, response_body={"id": "note-1"}))

    assert stored == StoredResponse(status_code=201, body={"id": "note-1"})


def test_row_with_another_hash_is_a_reused_key() -> None:
    with pytest.raises(IdempotencyKeyReusedError) as raised:
        _resolve(_record(request_hash=OTHER_REQUEST_HASH))

    assert raised.value.code == "IDEMPOTENCY_KEY_REUSED"
    assert raised.value.details == {}
    assert raised.value.log_context == {"scope": SCOPE}


def test_in_progress_row_with_another_hash_is_a_reused_key() -> None:
    record = _record(
        request_hash=OTHER_REQUEST_HASH,
        state=IdempotencyState.IN_PROGRESS.value,
        response_status=None,
    )

    with pytest.raises(IdempotencyKeyReusedError):
        _resolve(record)


def test_in_progress_row_asks_to_retry_two_seconds_later() -> None:
    record = _record(state=IdempotencyState.IN_PROGRESS.value, response_status=None)

    with pytest.raises(IdempotencyKeyInProgressError) as raised:
        _resolve(record)

    assert raised.value.code == "IDEMPOTENCY_KEY_IN_PROGRESS"
    assert raised.value.details == {"retry_at": NOW + timedelta(seconds=2)}


@pytest.mark.parametrize(
    "record",
    [
        _record(state=IdempotencyState.COMPLETED.value, response_status=None),
        _record(state="unknown", response_status=200),
    ],
)
def test_row_that_cannot_be_trusted_is_a_dependency_failure(record: IdempotencyRecord) -> None:
    with pytest.raises(InvalidDependencyStateError) as raised:
        _resolve(record)

    assert raised.value.code == "DEPENDENCY_UNAVAILABLE"


def test_key_expires_seven_days_after_creation() -> None:
    assert expiry_of(NOW) == NOW + timedelta(days=7)


def test_complete_stores_the_encoded_response_and_returns_it() -> None:
    store = RecordingStore()
    idempotent_request = _idempotent_request(store)
    note_id = uuid4()

    response = asyncio.run(idempotent_request.complete(201, {"id": note_id, "created_at": NOW}))

    expected_body = {"id": str(note_id), "created_at": NOW.isoformat()}
    assert store.completed == [StoredResponse(status_code=201, body=expected_body)]
    assert idempotent_request.is_completed
    assert response.status_code == 201
    assert json.loads(bytes(response.body)) == expected_body
    assert bytes(response.body) == bytes(stored_http_response(store.completed[0]).body)


def test_complete_without_a_body_returns_an_empty_response() -> None:
    store = RecordingStore()

    response = asyncio.run(_idempotent_request(store).complete(204))

    assert store.completed == [StoredResponse(status_code=204, body=None)]
    assert response.status_code == 204
    assert bytes(response.body) == b""


@pytest.mark.parametrize("status_code", [199, 300, 400, 409, 500])
def test_complete_refuses_a_response_outside_2xx(status_code: int) -> None:
    store = RecordingStore()
    idempotent_request = _idempotent_request(store)

    with pytest.raises(IdempotencyUsageError):
        asyncio.run(idempotent_request.complete(status_code, {"id": "note-1"}))

    assert store.completed == []
    assert not idempotent_request.is_completed


def test_complete_refuses_a_second_response() -> None:
    store = RecordingStore()
    idempotent_request = _idempotent_request(store)
    asyncio.run(idempotent_request.complete(201, {"id": "note-1"}))

    with pytest.raises(IdempotencyUsageError):
        asyncio.run(idempotent_request.complete(201, {"id": "note-2"}))

    assert len(store.completed) == 1


def test_dependency_requires_a_scope() -> None:
    with pytest.raises(IdempotencyUsageError):
        idempotency_dependency("", principal_dependency=object, session_dependency=object)


def _dependency(scope: str = SCOPE) -> Any:
    async def principal() -> CurrentPrincipal:
        return CurrentPrincipal(
            user_id=uuid4(),
            session_id=uuid4(),
            role=UserRole.USER,
            authorization_version=1,
        )

    async def session() -> object:
        return object()

    return idempotency_dependency(scope, principal_dependency=principal, session_dependency=session)


def test_route_documents_the_header_and_the_conflict_responses() -> None:
    application = FastAPI()

    @application.post("/notes", operation_id=SCOPE, responses=IDEMPOTENCY_RESPONSES)
    async def create_note(idempotency: IdempotentRequest = Depends(_dependency())) -> None:
        return None

    operation = application.openapi()["paths"]["/notes"]["post"]
    header = next(parameter for parameter in operation["parameters"] if parameter["in"] == "header")
    conflict = operation["responses"]["409"]

    assert header["name"] == "Idempotency-Key"
    assert header["required"] is True
    assert (header["schema"]["type"], header["schema"]["format"]) == ("string", "uuid")
    assert conflict["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorResponse"
    }
    assert "IDEMPOTENCY_KEY_REUSED" in conflict["description"]
    assert "IDEMPOTENCY_KEY_IN_PROGRESS" in conflict["description"]


def test_routes_with_their_operation_ids_as_scopes_are_accepted() -> None:
    application = FastAPI()

    @application.post("/notes", operation_id=SCOPE)
    async def create_note(idempotency: IdempotentRequest = Depends(_dependency())) -> None:
        return None

    @application.post("/plain")
    async def plain() -> None:
        return None

    validate_idempotency_scopes(application.routes)


def test_two_routes_with_the_same_scope_are_refused() -> None:
    application = FastAPI()

    @application.post("/notes", operation_id=SCOPE)
    async def create_note(idempotency: IdempotentRequest = Depends(_dependency())) -> None:
        return None

    @application.put("/notes", operation_id=SCOPE)
    async def replace_note(idempotency: IdempotentRequest = Depends(_dependency())) -> None:
        return None

    with pytest.raises(IdempotencyUsageError, match="declared by /notes and by /notes"):
        validate_idempotency_scopes(application.routes)


@pytest.mark.parametrize("operation_id", [None, "tests_create_other_note"])
def test_scope_that_differs_from_the_operation_id_is_refused(operation_id: str | None) -> None:
    application = FastAPI()

    @application.post("/notes", operation_id=operation_id)
    async def create_note(idempotency: IdempotentRequest = Depends(_dependency())) -> None:
        return None

    with pytest.raises(IdempotencyUsageError, match="must be equal"):
        validate_idempotency_scopes(application.routes)


def _included_application(router: APIRouter) -> FastAPI:
    application = FastAPI()
    api = APIRouter(prefix="/v1")
    api.include_router(router)
    application.include_router(api)
    return application


def test_scope_mismatch_in_an_included_router_is_refused() -> None:
    router = APIRouter(prefix="/notes")

    @router.post("", operation_id="tests_create_other_note")
    async def create_note(idempotency: IdempotentRequest = Depends(_dependency())) -> None:
        return None

    with pytest.raises(IdempotencyUsageError, match="/v1/notes.*must be equal"):
        validate_idempotency_scopes(_included_application(router).routes)


def test_duplicate_scope_in_an_included_router_is_refused() -> None:
    router = APIRouter(prefix="/notes")

    @router.post("", operation_id=SCOPE)
    async def create_note(idempotency: IdempotentRequest = Depends(_dependency())) -> None:
        return None

    @router.put("", operation_id=SCOPE)
    async def replace_note(idempotency: IdempotentRequest = Depends(_dependency())) -> None:
        return None

    with pytest.raises(IdempotencyUsageError, match="declared by /v1/notes and by /v1/notes"):
        validate_idempotency_scopes(_included_application(router).routes)


def test_included_router_with_matching_scopes_is_accepted() -> None:
    router = APIRouter(prefix="/notes")

    @router.post("", operation_id=SCOPE)
    async def create_note(idempotency: IdempotentRequest = Depends(_dependency())) -> None:
        return None

    validate_idempotency_scopes(_included_application(router).routes)


def test_route_with_form_parameters_fails_with_a_clear_defect() -> None:
    application = FastAPI()

    @application.post("/notes", operation_id=SCOPE)
    async def create_note(
        text: str = Form(),
        idempotency: IdempotentRequest = Depends(_dependency()),
    ) -> None:
        return None

    with pytest.raises(IdempotencyUsageError, match="Form and File parameters are not supported"):
        TestClient(application).post(
            "/notes",
            data={"text": "hello"},
            headers={"Idempotency-Key": str(uuid4())},
        )


@pytest.mark.parametrize("status_code", [204, 205])
def test_record_refuses_a_body_for_a_bodiless_status(status_code: int) -> None:
    store = RecordingStore()

    with pytest.raises(IdempotencyUsageError, match="cannot carry a body"):
        asyncio.run(_idempotent_request(store).record(status_code, {"id": "note-1"}))

    assert store.completed == []


@pytest.mark.parametrize(
    "body",
    [
        {"text": "a\x00b"},
        {"a\x00b": 1},
        {"items": [{"text": "\ud800"}]},
        {"score": float("nan")},
        {"score": float("inf")},
        {"created_at": NOW},
        {1: "value"},
    ],
)
def test_record_refuses_a_body_the_store_cannot_represent(body: Any) -> None:
    store = RecordingStore()

    with pytest.raises(IdempotencyUsageError):
        asyncio.run(_idempotent_request(store).record(201, body))

    assert store.completed == []


def test_record_is_the_transport_neutral_completion_port() -> None:
    store = RecordingStore()
    completion: IdempotencyCompletion = _idempotent_request(store)

    stored = asyncio.run(completion.record(201, {"id": "note-1", "score": 1.5}))

    assert stored == StoredResponse(status_code=201, body={"id": "note-1", "score": 1.5})
    assert store.completed == [stored]


def test_hash_accepts_a_body_with_an_escaped_lone_surrogate() -> None:
    lone_surrogate = b'{"text":"\\ud800"}'

    assert compute_request_hash(lone_surrogate, {}) == compute_request_hash(lone_surrogate, {})
    assert compute_request_hash(lone_surrogate, {}) != compute_request_hash(
        b'{"text":"\\udfff"}', {}
    )


def test_hash_ignores_the_textual_form_of_a_uuid_path_parameter() -> None:
    note_id = uuid4()
    body = b'{"text":"hello"}'
    expected = compute_request_hash(body, {"note_id": note_id})

    assert compute_request_hash(body, {"note_id": str(note_id).upper()}) == expected
    assert compute_request_hash(body, {"note_id": note_id.hex}) == expected
    assert compute_request_hash(body, {"slug": "Almaty"}) != compute_request_hash(
        body, {"slug": "almaty"}
    )
