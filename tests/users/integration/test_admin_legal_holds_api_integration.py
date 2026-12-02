"""Legal holds and the release of held scopes against the stack (admin foundation story 13-8;
BRQ-13 A11, R6; BRQ-02 A8; adversary F9). The audit port is the real audits service; the release
runs through the real worker (dispatcher, jobs and subscribers of the composition root)."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import dependencies
from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.media.application.mappers.user_event_mapper import parse_legal_hold_released
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserLegalHoldModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms
from tests.users.fakes import DataExportStorageFake
from tests.users.integration.test_data_export_integration import _run_worker
from tests.users.integration.test_process_account_deletions_integration import (
    _deleting_user,
    _deletion,
    _events,
    _run_job,
)

pytestmark = pytest.mark.integration

REASON = "Matter closed by letter 5"


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


@pytest.fixture(autouse=True)
def storage(monkeypatch: pytest.MonkeyPatch) -> DataExportStorageFake:
    fake = DataExportStorageFake()
    monkeypatch.setattr(dependencies, "get_worker_object_storage", lambda: fake)
    return fake


def _headers(client: TestClient, role: str) -> tuple[Staff, dict[str, str]]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200
    return staff, auth_headers(response.json()["access_token"])


def _create(client: TestClient, headers: dict[str, str], user_id: UUID, **body: Any) -> Any:
    return client.post(
        f"/v1/admin/users/{user_id}/legal-holds",
        headers=headers,
        json={"reason": "Authority request 17", "case_id": None, **body},
    )


def _release(client: TestClient, headers: dict[str, str], user_id: UUID, hold_id: Any) -> Any:
    return client.post(
        f"/v1/admin/users/{user_id}/legal-holds/{hold_id}/release",
        headers=headers,
        json={"reason": REASON},
    )


def _seed_hold(
    user_id: UUID, placed_by: UUID, *, module: str, object_type: str, object_ids: list[UUID]
) -> UUID:
    """A hold as the admin API would store it, with a real staff member as its placer."""
    hold_id = uuid4()

    async def command(session: AsyncSession) -> None:
        session.add(
            UserLegalHoldModel(
                id=hold_id,
                user_id=user_id,
                reason="Synthetic hold",
                placed_by=placed_by,
                placed_at=datetime.now(UTC) - timedelta(days=1),
                scope="case evidence",
                held_module=module,
                held_object_type=object_type,
                held_object_ids=object_ids,
            )
        )
        await session.commit()

    run_db_operation(command)
    return hold_id


def _stored(hold_id: UUID) -> UserLegalHoldModel:
    async def read(session: AsyncSession) -> UserLegalHoldModel:
        return (
            await session.execute(
                select(UserLegalHoldModel)
                .where(UserLegalHoldModel.id == hold_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()

    return run_db_operation(read)


def _audits(action: str) -> list[AuditActionEntryModel]:
    async def read(session: AsyncSession) -> list[AuditActionEntryModel]:
        result = await session.execute(
            select(AuditActionEntryModel).where(AuditActionEntryModel.action == action)
        )
        return list(result.scalars())

    return run_db_operation(read)


def _job_requests() -> list[OutboxEventModel]:
    async def read(session: AsyncSession) -> list[OutboxEventModel]:
        result = await session.execute(
            select(OutboxEventModel).where(OutboxEventModel.name == "job:users.release_held_scopes")
        )
        return list(result.scalars())

    return run_db_operation(read)


def test_a_hold_with_a_case_keeps_the_case_evidence_and_is_audited(
    client: TestClient, integration_settings: Any
) -> None:
    person = create_authenticated_user(client, integration_settings)
    case_id = uuid4()
    staff, headers = _headers(client, "moderator")

    response = _create(client, headers, person.id, case_id=str(case_id))

    assert response.status_code == 201, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminLegalHoldResponse")
    assert (body["user_id"], body["case_id"], body["released_at"]) == (
        str(person.id),
        str(case_id),
        None,
    )
    assert body["placed_by"]["user_id"] == str(staff.user_id)
    stored = _stored(UUID(body["hold_id"]))
    assert (stored.held_module, stored.held_object_type, stored.held_object_ids) == (
        "reports",
        "case",
        [case_id],
    )
    assert stored.scope == f"case:{case_id} evidence"
    [entry] = _audits("users.legal_hold.placed")
    assert (entry.actor_id, entry.object_id, entry.case_id, entry.reason) == (
        staff.user_id,
        person.id,
        case_id,
        "Authority request 17",
    )


def test_a_hold_without_a_case_names_the_account(
    client: TestClient, integration_settings: Any
) -> None:
    person = create_authenticated_user(client, integration_settings)
    _, headers = _headers(client, "admin")

    body = _create(client, headers, person.id).json()

    stored = _stored(UUID(body["hold_id"]))
    assert (stored.held_module, stored.held_object_type, stored.held_object_ids) == (
        "users",
        "account",
        [],
    )
    assert stored.scope == "Authority request 17"


def test_support_cannot_place_a_hold_and_a_staff_row_or_unknown_user_is_not_found(
    client: TestClient, integration_settings: Any
) -> None:
    person = create_authenticated_user(client, integration_settings)
    staff, admin_headers = _headers(client, "admin")
    _, support_headers = _headers(client, "support")

    forbidden = _create(client, support_headers, person.id)
    unknown = _create(client, admin_headers, uuid4())
    staff_row = _create(client, admin_headers, staff.user_id)

    assert_error_response(forbidden, status=403, error_code="FORBIDDEN")
    assert_error_response(unknown, status=404, error_code="USER_NOT_FOUND")
    assert_error_response(staff_row, status=404, error_code="USER_NOT_FOUND")
    assert _audits("users.legal_hold.placed") == []


def test_the_reason_is_required_and_the_case_is_a_uuid(
    client: TestClient, integration_settings: Any
) -> None:
    person = create_authenticated_user(client, integration_settings)
    _, headers = _headers(client, "admin")

    short = _create(client, headers, person.id, reason="no")
    bad_case = _create(client, headers, person.id, case_id="not-a-uuid")
    missing = client.post(
        f"/v1/admin/users/{person.id}/legal-holds",
        headers=headers,
        json={"reason": "Authority request 17"},
    )

    assert (short.status_code, bad_case.status_code, missing.status_code) == (422, 422, 422)


def test_a_release_ends_the_hold_requests_the_job_and_is_audited(
    client: TestClient, integration_settings: Any
) -> None:
    person = create_authenticated_user(client, integration_settings)
    staff, headers = _headers(client, "admin")
    hold_id = _create(client, headers, person.id).json()["hold_id"]

    response = _release(client, headers, person.id, hold_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminLegalHoldResponse")
    assert body["released_by"]["user_id"] == str(staff.user_id)
    stored = _stored(UUID(hold_id))
    assert (stored.released_by, stored.released_at is not None) == (staff.user_id, True)
    assert len(_job_requests()) == 1
    [entry] = _audits("users.legal_hold.released")
    assert (entry.object_id, entry.reason, entry.details) == (
        person.id,
        REASON,
        {"hold_id": hold_id},
    )


def test_a_second_release_is_a_conflict_and_an_unknown_hold_is_not_found(
    client: TestClient, integration_settings: Any
) -> None:
    person = create_authenticated_user(client, integration_settings)
    other = create_authenticated_user(client, integration_settings)
    _, headers = _headers(client, "moderator")
    hold_id = _create(client, headers, person.id).json()["hold_id"]
    assert _release(client, headers, person.id, hold_id).status_code == 200

    again = _release(client, headers, person.id, hold_id)
    unknown = _release(client, headers, person.id, uuid4())
    wrong_user = _release(client, headers, other.id, hold_id)

    assert_error_response(again, status=409, error_code="ADMIN_LEGAL_HOLD_ALREADY_RELEASED")
    assert_error_response(unknown, status=404, error_code="ADMIN_LEGAL_HOLD_NOT_FOUND")
    assert_error_response(wrong_user, status=404, error_code="ADMIN_LEGAL_HOLD_NOT_FOUND")
    assert len(_job_requests()) == 1


def test_a_hold_placed_on_a_running_deletion_shows_in_its_held_scopes(
    client: TestClient, integration_settings: Any
) -> None:
    user = _deleting_user(client, integration_settings)
    case_id = uuid4()
    _, headers = _headers(client, "admin")
    hold_id = _create(client, headers, user.id, case_id=str(case_id)).json()["hold_id"]

    _run_job(integration_settings)

    deletion = _deletion(user.id)
    assert deletion.status == "partially_held"
    assert deletion.held_scopes == [
        {
            "hold_id": hold_id,
            "module": "reports",
            "object_type": "case",
            "object_ids": [str(case_id)],
        }
    ]


def test_releasing_holds_emits_the_released_scopes_through_the_real_worker(
    client: TestClient, integration_settings: Any
) -> None:
    user = _deleting_user(client, integration_settings)
    message_ids = [uuid4(), uuid4()]
    media_id = uuid4()
    staff, headers = _headers(client, "admin")
    chats_hold = _seed_hold(
        user.id, staff.user_id, module="chats", object_type="message", object_ids=message_ids
    )
    media_hold = _seed_hold(
        user.id, staff.user_id, module="media", object_type="media", object_ids=[media_id]
    )
    _run_job(integration_settings)
    assert _deletion(user.id).status == "partially_held"

    # Releasing one hold emits its scope only; the request stays partially held.
    assert _release(client, headers, user.id, chats_hold).status_code == 200
    _run_worker(integration_settings)

    [chats_event] = _events(user.id, "users.legal_hold.released")
    assert chats_event["hold_id"] == str(chats_hold)
    assert (chats_event["module"], chats_event["object_type"]) == ("chats", "message")
    assert chats_event["object_ids"] == [str(message_id) for message_id in message_ids]
    assert chats_event["user_id"] == str(user.id) and chats_event["released_at"]
    deletion = _deletion(user.id)
    assert (deletion.status, deletion.completed_at) == ("partially_held", None)
    assert [scope["hold_id"] for scope in deletion.held_scopes] == [str(media_hold)]

    # Releasing the last one completes the request; a rerun emits nothing more.
    assert _release(client, headers, user.id, media_hold).status_code == 200
    _run_worker(integration_settings)
    _run_worker(integration_settings, job="users.release_held_scopes")

    events = _events(user.id, "users.legal_hold.released")
    assert [event["hold_id"] for event in events] == [str(chats_hold), str(media_hold)]
    deletion = _deletion(user.id)
    assert (deletion.status, deletion.held_scopes) == ("completed", None)
    assert deletion.completed_at is not None
    # The event media subscribes to carries what its mapper reads: the producer's own payload.
    command = parse_legal_hold_released(events[1])
    assert command is not None
    assert (command.user_id, command.media_ids, command.all_media) == (
        user.id,
        frozenset({media_id}),
        False,
    )
    assert parse_legal_hold_released(events[0]) is None
