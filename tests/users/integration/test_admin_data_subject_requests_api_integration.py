"""Data-subject requests staff run and the deletion monitor against the stack (admin foundation
story 13-9; BRQ-13 S3 step 3, A11, A12, R7, R8, AC9, 4.6; BRQ-02 S5, S6). The phone challenge,
the sessions, the audit log and the worker are the real ones; only the SMS provider records what
it is asked to send."""

import re
from collections.abc import Generator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.core import dependencies
from app.core.dependencies import get_sms_provider
from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import (
    AuditAccessEntryModel,
    AuditActionEntryModel,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthIdentityModel
from app.modules.users.domain.rules.age import ALMATY
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserConsentRecordModel,
    UserDataExportModel,
    UserDataSubjectRequestModel,
    UserDeletionModel,
)
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)
from tests.users.fakes import DataExportStorageFake
from tests.users.integration.test_data_export_integration import _run_worker
from tests.users.integration.test_process_account_deletions_integration import (
    _deletion,
    _run_job,
    _seed_legal_hold,
)

pytestmark = pytest.mark.integration

REQUESTS = "/v1/admin/users/{user_id}/data-subject-requests"
DELETIONS = "/v1/admin/account-deletions"


class SmsSpy:
    messages: list[SmsMessage] = []

    async def send(self, message: SmsMessage) -> SmsReceipt:
        SmsSpy.messages.append(message)
        return SmsReceipt(message_id="synthetic")


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    SmsSpy.messages = []
    app: Any = integration_client.app
    app.dependency_overrides[get_sms_provider] = SmsSpy
    yield integration_client
    app.dependency_overrides.pop(get_sms_provider, None)


@pytest.fixture(autouse=True)
def storage(monkeypatch: pytest.MonkeyPatch) -> DataExportStorageFake:
    fake = DataExportStorageFake()
    monkeypatch.setattr(dependencies, "get_worker_object_storage", lambda: fake)
    return fake


def _headers(client: TestClient, role: str) -> tuple[Staff, dict[str, str]]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200, response.text
    return staff, auth_headers(response.json()["access_token"])


def _person(client: TestClient, settings: Any, *, phone: bool = True) -> AuthenticatedUser:
    user = create_authenticated_user(client, settings)
    if phone:

        async def command(session: AsyncSession) -> None:
            session.add(
                AuthIdentityModel(
                    user_id=user.id,
                    provider="phone",
                    subject=f"+7701{uuid4().int % 10**7:07d}",
                    verified_at=datetime.now(UTC),
                )
            )
            await session.commit()

        run_db_operation(command)
    return user


def _code() -> str:
    match = re.search(r"\b(\d{6})\b", SmsSpy.messages[-1].text)
    assert match is not None
    return match.group(1)


def _create(client: TestClient, headers: dict[str, str], user_id: UUID, **values: Any) -> Any:
    body = {
        "kind": "deletion",
        "received_via": "email",
        "received_at": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
        "note": "E-mail of 28 November",
        **values,
    }
    return client.post(REQUESTS.format(user_id=user_id), headers=headers, json=body)


def _verify(
    client: TestClient, headers: dict[str, str], user_id: UUID, request_id: Any, code: str
) -> Any:
    return client.post(
        f"{REQUESTS.format(user_id=user_id)}/{request_id}/verify",
        headers=headers,
        json={"code": code},
    )


def _execute(client: TestClient, headers: dict[str, str], user_id: UUID, request_id: Any) -> Any:
    return client.post(f"{REQUESTS.format(user_id=user_id)}/{request_id}/execute", headers=headers)


def _verified(client: TestClient, headers: dict[str, str], user_id: UUID, **values: Any) -> str:
    created = _create(client, headers, user_id, **values)
    assert created.status_code == 201, created.text
    request_id = created.json()["request_id"]
    assert _verify(client, headers, user_id, request_id, _code()).status_code == 200
    return str(request_id)


def _stored(request_id: Any) -> UserDataSubjectRequestModel:
    async def read(session: AsyncSession) -> UserDataSubjectRequestModel:
        return (
            await session.execute(
                select(UserDataSubjectRequestModel)
                .where(UserDataSubjectRequestModel.id == UUID(str(request_id)))
                .execution_options(populate_existing=True)
            )
        ).scalar_one()

    return run_db_operation(read)


def _audit_actions(action: str) -> list[AuditActionEntryModel]:
    async def read(session: AsyncSession) -> list[AuditActionEntryModel]:
        result = await session.execute(
            select(AuditActionEntryModel).where(AuditActionEntryModel.action == action)
        )
        return list(result.scalars())

    return run_db_operation(read)


def _audit_accesses(kind: str) -> list[AuditAccessEntryModel]:
    async def read(session: AsyncSession) -> list[AuditAccessEntryModel]:
        result = await session.execute(
            select(AuditAccessEntryModel).where(AuditAccessEntryModel.access_kind == kind)
        )
        return list(result.scalars())

    return run_db_operation(read)


def _working_days_after(start: date, days: int) -> date:
    current = start
    while days:
        current += timedelta(days=1)
        if current.weekday() < 5:
            days -= 1
    return current


# --- create -----------------------------------------------------------------------------------


def test_creating_a_request_sends_the_code_to_the_registered_phone_and_stores_the_window(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings)
    staff, headers = _headers(client, "admin")

    response = _create(client, headers, person.id)

    assert response.status_code == 201, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminDataSubjectRequestResponse")
    assert (body["status"], body["kind"], body["due_on"], body["verified_at"]) == (
        "awaiting_verification",
        "deletion",
        None,
        None,
    )
    assert body["created_by"]["user_id"] == str(staff.user_id)
    window = datetime.fromisoformat(body["verification_expires_at"]) - datetime.fromisoformat(
        body["verification_sent_at"]
    )
    assert abs(window - timedelta(minutes=30)) < timedelta(seconds=5)
    assert len(SmsSpy.messages) == 1
    assert _code() not in response.text
    stored = _stored(body["request_id"])
    assert (stored.challenge_id is not None, stored.failed_attempts) == (True, 0)
    [entry] = _audit_actions("users.data_subject_request.created")
    assert (entry.actor_id, entry.object_id) == (staff.user_id, person.id)
    assert _code() not in str(entry.details)


def test_an_account_without_a_phone_is_refused_and_nothing_is_stored(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings, phone=False)
    _, headers = _headers(client, "admin")

    response = _create(client, headers, person.id)

    assert_error_response(response, status=409, error_code="ADMIN_DSR_PHONE_MISSING")
    assert SmsSpy.messages == []

    async def count(session: AsyncSession) -> int:
        return len((await session.execute(select(UserDataSubjectRequestModel))).scalars().all())

    assert run_db_operation(count) == 0


def test_a_second_open_request_of_a_kind_is_a_conflict_but_another_kind_is_not(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings)
    _, headers = _headers(client, "super_admin")
    assert _create(client, headers, person.id).status_code == 201

    again = _create(client, headers, person.id)
    other_kind = _create(client, headers, person.id, kind="export")

    assert_error_response(again, status=409, error_code="ADMIN_DSR_ALREADY_OPEN")
    assert other_kind.status_code == 201


def test_only_admin_and_super_admin_run_a_request_and_support_reads(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings)
    _, admin_headers = _headers(client, "admin")
    request_id = _create(client, admin_headers, person.id).json()["request_id"]

    for role in ("moderator", "support"):
        _, headers = _headers(client, role)
        for response in (
            _create(client, headers, person.id),
            _verify(client, headers, person.id, request_id, "123456"),
            _execute(client, headers, person.id, request_id),
        ):
            assert_error_response(response, status=403, error_code="FORBIDDEN")
    _, support = _headers(client, "support")
    assert client.get(REQUESTS.format(user_id=person.id), headers=support).status_code == 200
    _, moderator = _headers(client, "moderator")
    assert_error_response(
        client.get(REQUESTS.format(user_id=person.id), headers=moderator),
        status=403,
        error_code="FORBIDDEN",
    )


def test_an_unknown_or_staff_account_has_no_request(client: TestClient) -> None:
    other_staff = Staff("support")
    _, headers = _headers(client, "admin")

    unknown = _create(client, headers, uuid4())
    staff_row = _create(client, headers, other_staff.user_id)

    assert_error_response(unknown, status=404, error_code="USER_NOT_FOUND")
    assert_error_response(staff_row, status=404, error_code="USER_NOT_FOUND")


# --- verify -----------------------------------------------------------------------------------


def test_a_correct_code_verifies_the_request(client: TestClient, integration_settings: Any) -> None:
    person = _person(client, integration_settings)
    staff, headers = _headers(client, "admin")
    request_id = _create(client, headers, person.id).json()["request_id"]

    response = _verify(client, headers, person.id, request_id, _code())

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "verified"
    assert response.json()["verified_at"] is not None
    assert _stored(request_id).status == "verified"
    [entry] = _audit_actions("users.data_subject_request.verified")
    assert (entry.actor_id, entry.object_id) == (staff.user_id, person.id)


def test_wrong_codes_are_counted_and_the_fifth_rejects_the_request(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings)
    _, headers = _headers(client, "admin")
    request_id = _create(client, headers, person.id).json()["request_id"]
    wrong = "000000" if _code() != "000000" else "111111"

    for attempt in range(1, 5):
        response = _verify(client, headers, person.id, request_id, wrong)
        assert_error_response(response, status=400, error_code="OTP_CODE_INVALID")
        assert _stored(request_id).failed_attempts == attempt
        assert _stored(request_id).status == "awaiting_verification"
    fifth = _verify(client, headers, person.id, request_id, wrong)

    assert_error_response(fifth, status=400, error_code="OTP_CODE_INVALID")
    assert _stored(request_id).status == "rejected"
    again = _verify(client, headers, person.id, request_id, _code())
    assert_error_response(again, status=409, error_code="ADMIN_DSR_INVALID_STATE")
    executed = _execute(client, headers, person.id, request_id)
    assert_error_response(executed, status=409, error_code="ADMIN_DSR_INVALID_STATE")


def test_a_window_that_has_ended_rejects_the_request(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings)
    _, headers = _headers(client, "admin")
    request_id = _create(client, headers, person.id).json()["request_id"]

    async def end_window(session: AsyncSession) -> None:
        await session.execute(
            update(UserDataSubjectRequestModel)
            .where(UserDataSubjectRequestModel.id == UUID(request_id))
            .values(verification_expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        await session.commit()

    run_db_operation(end_window)

    response = _verify(client, headers, person.id, request_id, _code())

    assert_error_response(response, status=410, error_code="ADMIN_DSR_VERIFICATION_EXPIRED")
    assert _stored(request_id).status == "rejected"


def test_a_request_the_user_does_not_have_is_not_found_and_the_code_must_be_six_digits(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings)
    other = _person(client, integration_settings)
    _, headers = _headers(client, "admin")
    request_id = _create(client, headers, person.id).json()["request_id"]

    unknown = _verify(client, headers, person.id, uuid4(), "123456")
    foreign = _verify(client, headers, other.id, request_id, "123456")
    short = _verify(client, headers, person.id, request_id, "12345")

    assert_error_response(unknown, status=404, error_code="ADMIN_DSR_NOT_FOUND")
    assert_error_response(foreign, status=404, error_code="ADMIN_DSR_NOT_FOUND")
    assert short.status_code == 422


# --- execute ----------------------------------------------------------------------------------


def test_an_unverified_request_is_not_executed(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings)
    _, headers = _headers(client, "admin")
    request_id = _create(client, headers, person.id).json()["request_id"]

    response = _execute(client, headers, person.id, request_id)

    assert_error_response(response, status=409, error_code="ADMIN_DSR_NOT_VERIFIED")
    assert _audit_accesses("deletion") == []


def test_executing_an_export_starts_a_staff_export_the_worker_builds(
    client: TestClient, integration_settings: Any, storage: DataExportStorageFake
) -> None:
    person = _person(client, integration_settings)
    staff, headers = _headers(client, "admin")
    request_id = _verified(client, headers, person.id, kind="export")

    response = _execute(client, headers, person.id, request_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminDataSubjectRequestResponse")
    assert (body["status"], body["deletion_id"]) == ("executed", None)
    expected_due = _working_days_after(datetime.now(UTC).astimezone().date(), 10)
    assert abs((date.fromisoformat(body["due_on"]) - expected_due).days) <= 1

    async def read(session: AsyncSession) -> UserDataExportModel:
        return (
            await session.execute(
                select(UserDataExportModel).where(UserDataExportModel.id == UUID(body["export_id"]))
            )
        ).scalar_one()

    export = run_db_operation(read)
    assert (export.source, export.actor_id, export.user_id) == ("staff", staff.user_id, person.id)
    assert export.verified_at is not None and export.status == "preparing"
    assert [e.access_kind for e in _audit_accesses("data_export")] == ["data_export"]
    [entry] = _audit_actions("users.data_subject_request.executed")
    assert entry.details["kind"] == "export"
    _run_worker(integration_settings)
    assert run_db_operation(read).status == "ready"
    assert any(key.startswith(f"exports/{person.id}/") for key in storage.objects)
    again = _execute(client, headers, person.id, request_id)
    assert_error_response(again, status=409, error_code="ADMIN_DSR_INVALID_STATE")


def test_executing_a_deletion_blocks_sign_in_withdraws_c5_and_lists_in_the_monitor(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings)
    staff, headers = _headers(client, "admin")

    async def grant_c5(session: AsyncSession) -> None:
        session.add(
            UserConsentRecordModel(
                user_id=person.id,
                consent_type="c5",
                granted=True,
                documents=[],
                method="registration",
                recorded_at=datetime.now(UTC),
            )
        )
        await session.commit()

    run_db_operation(grant_c5)
    request_id = _verified(client, headers, person.id, kind="deletion")

    response = _execute(client, headers, person.id, request_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["export_id"]) == ("executed", None)
    deletion = _deletion(person.id)
    assert (deletion.source, deletion.reason, deletion.status) == (
        "staff",
        "data_subject_request",
        "sign_in_blocked",
    )
    assert (deletion.actor_id, str(deletion.id)) == (staff.user_id, body["deletion_id"])
    assert deletion.verified_at is not None and deletion.verified_at != deletion.requested_at
    assert date.fromisoformat(body["due_on"]) == deletion.due_on
    assert client.get("/v1/users/me", headers=auth_headers(person.access_token)).status_code == 401

    async def latest_c5(session: AsyncSession) -> tuple[bool, str]:
        row = (
            await session.execute(
                select(UserConsentRecordModel)
                .where(
                    UserConsentRecordModel.user_id == person.id,
                    UserConsentRecordModel.consent_type == "c5",
                )
                .order_by(UserConsentRecordModel.recorded_at.desc())
                .limit(1)
            )
        ).scalar_one()
        return row.granted, row.method

    assert run_db_operation(latest_c5) == (False, "deletion")
    assert [e.access_kind for e in _audit_accesses("deletion")] == ["deletion"]

    async def requested(session: AsyncSession) -> list[dict[str, Any]]:
        rows = await session.execute(
            select(OutboxEventModel.payload).where(
                OutboxEventModel.name == "users.user.deletion_requested"
            )
        )
        return [dict(payload) for payload in rows.scalars()]

    assert [event["reason"] for event in run_db_operation(requested)] == ["staff"]
    listed = client.get(DELETIONS, headers=headers).json()
    assert_matches_contract_schema(listed, "AdminAccountDeletionPageResponse")
    [item] = listed["items"]
    assert (item["user_id"], item["source"], item["reason"]) == (
        str(person.id),
        "staff",
        "data_subject_request",
    )
    assert item["executed_by"]["user_id"] == str(staff.user_id)
    assert item["status"] == "sign_in_blocked"


def test_a_user_who_already_has_a_deletion_is_a_conflict_on_execution(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings)
    _, headers = _headers(client, "admin")
    first = _verified(client, headers, person.id, kind="deletion")
    assert _execute(client, headers, person.id, first).status_code == 200
    second = _create(client, headers, person.id, kind="deletion")
    assert second.status_code == 201
    assert (
        _verify(client, headers, person.id, second.json()["request_id"], _code()).status_code == 200
    )

    response = _execute(client, headers, person.id, second.json()["request_id"])

    assert_error_response(response, status=409, error_code="DELETION_ALREADY_REQUESTED")
    assert _stored(second.json()["request_id"]).status == "verified"


def test_a_staff_deletion_with_a_legal_hold_ends_partially_held_and_shows_the_hold(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings)
    _, headers = _headers(client, "admin")
    request_id = _verified(client, headers, person.id, kind="deletion")
    hold_id = _seed_legal_hold(
        person.id, module="chats", object_type="message", object_ids=[uuid4()]
    )
    assert _execute(client, headers, person.id, request_id).status_code == 200

    _run_job(integration_settings)

    [item] = client.get(DELETIONS, headers=headers, params={"status": "partially_held"}).json()[
        "items"
    ]
    assert item["held_scopes"] == [
        {"scope": "case evidence", "reason": "Synthetic hold", "case_id": None}
    ]
    assert (item["status"], item["completed_at"]) == ("partially_held", None)
    assert str(hold_id) in str(_deletion(person.id).held_scopes)


# --- lists ------------------------------------------------------------------------------------


def test_the_request_list_sorts_by_due_date_with_unstarted_requests_last(
    client: TestClient, integration_settings: Any
) -> None:
    person = _person(client, integration_settings)
    _, headers = _headers(client, "admin")
    executed = _verified(client, headers, person.id, kind="export")
    assert _execute(client, headers, person.id, executed).status_code == 200
    waiting = _create(client, headers, person.id, kind="deletion").json()["request_id"]
    url = REQUESTS.format(user_id=person.id)

    asc = client.get(url, headers=headers, params={"sort_key": "due_on", "sorting_method": "asc"})
    desc = client.get(url, headers=headers, params={"sort_key": "due_on", "sorting_method": "desc"})
    created = client.get(url, headers=headers)
    refused = client.get(url, headers=headers, params={"sort_key": "kind"})

    assert [item["request_id"] for item in asc.json()["items"]] == [executed, waiting]
    assert [item["request_id"] for item in desc.json()["items"]] == [executed, waiting]
    assert_matches_contract_schema(created.json(), "AdminDataSubjectRequestPageResponse")
    assert created.json()["pagination"]["total_items"] == 2
    assert_error_response(refused, status=422, error_code="INVALID_SORT_KEY")
    assert_error_response(
        client.get(REQUESTS.format(user_id=uuid4()), headers=headers),
        status=404,
        error_code="USER_NOT_FOUND",
    )


def _seed_deletion(
    user_id: UUID,
    *,
    due_on: date,
    status: str = "sign_in_blocked",
    requested_at: datetime | None = None,
) -> UUID:
    deletion_id = uuid4()
    moment = requested_at or datetime.now(UTC)

    async def command(session: AsyncSession) -> None:
        session.add(
            UserDeletionModel(
                id=deletion_id,
                user_id=user_id,
                source="user",
                reason="user_request",
                requested_at=moment,
                verified_at=moment,
                sign_in_blocked_at=moment,
                due_on=due_on,
                status=status,
                completed_at=moment if status == "completed" else None,
            )
        )
        await session.commit()

    run_db_operation(command)
    return deletion_id


def test_the_deletion_monitor_filters_by_status_and_due_soon_and_sorts(
    client: TestClient, integration_settings: Any
) -> None:
    today = datetime.now(UTC).astimezone().date()
    soon = _seed_deletion(create_authenticated_user(client, integration_settings).id, due_on=today)
    later = _seed_deletion(
        create_authenticated_user(client, integration_settings).id,
        due_on=today + timedelta(days=14),
        requested_at=datetime.now(UTC) - timedelta(days=1),
    )
    done = _seed_deletion(
        create_authenticated_user(client, integration_settings).id,
        due_on=today - timedelta(days=3),
        status="completed",
    )
    _, headers = _headers(client, "support")

    def ids(**params: Any) -> list[str]:
        response = client.get(DELETIONS, headers=headers, params=params)
        assert response.status_code == 200, response.text
        return [item["deletion_id"] for item in response.json()["items"]]

    assert ids() == [str(done), str(soon), str(later)]
    assert ids(due_soon="true") == [str(soon)]
    assert set(ids(due_soon="false")) == {str(later), str(done)}
    assert ids(status="completed") == [str(done)]
    assert ids(sort_key="requested_at", sorting_method="asc")[0] == str(later)
    soon_item = next(
        item
        for item in client.get(DELETIONS, headers=headers).json()["items"]
        if item["deletion_id"] == str(soon)
    )
    assert (soon_item["due_soon"], soon_item["executed_by"]) == (True, None)
    done_item = next(
        item
        for item in client.get(DELETIONS, headers=headers).json()["items"]
        if item["deletion_id"] == str(done)
    )
    assert done_item["due_soon"] is False
    refused = client.get(DELETIONS, headers=headers, params={"sort_key": "user_id"})
    assert_error_response(refused, status=422, error_code="INVALID_SORT_KEY")
    _, moderator = _headers(client, "moderator")
    assert_error_response(
        client.get(DELETIONS, headers=moderator), status=403, error_code="FORBIDDEN"
    )


def test_an_open_case_shows_as_a_case_scope_without_a_hold(
    client: TestClient, integration_settings: Any
) -> None:
    person = create_authenticated_user(client, integration_settings)
    case_id = uuid4()
    deletion_id = _seed_deletion(person.id, due_on=date(2026, 12, 20), status="partially_held")

    async def hold(session: AsyncSession) -> None:
        await session.execute(
            update(UserDeletionModel)
            .where(UserDeletionModel.id == deletion_id)
            .values(
                held_scopes=[
                    {
                        "hold_id": str(case_id),
                        "module": "media",
                        "object_type": "media",
                        "object_ids": [],
                    }
                ]
            )
        )
        await session.commit()

    run_db_operation(hold)
    _, headers = _headers(client, "admin")

    [item] = client.get(DELETIONS, headers=headers).json()["items"]

    [scope] = item["held_scopes"]
    assert (scope["scope"], scope["case_id"]) == (f"case:{case_id}", str(case_id))
    assert scope["reason"]


# --- the due-soon alert -------------------------------------------------------------------------


class AlertSpy:
    calls: list[
        tuple[str, tuple[str, ...], str | None, UUID | None, tuple[tuple[str, str], ...]]
    ] = []

    async def send(
        self,
        session: AsyncSession,
        alert_type: str,
        roles: Any,
        object_type: str | None,
        object_id: UUID | None,
        params: Any,
    ) -> None:
        AlertSpy.calls.append(
            (
                alert_type,
                tuple(sorted(roles)),
                object_type,
                object_id,
                tuple(sorted(params.items())),
            )
        )


def test_a_request_close_to_its_deadline_sends_the_staff_alert_and_is_still_erased(
    client: TestClient, integration_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    AlertSpy.calls = []
    monkeypatch.setattr(dependencies, "get_staff_alert_service", lambda: AlertSpy())
    soon_user = create_authenticated_user(client, integration_settings)
    deletion_id = _seed_deletion(soon_user.id, due_on=datetime.now(UTC).astimezone().date())

    _run_job(integration_settings)

    # The worker may tick the job more than once; each tick alerts again until the request is
    # erased (the alert service dedupes by object).
    assert AlertSpy.calls
    assert set(AlertSpy.calls) == {
        (
            "deletion_due_soon",
            ("admin", "super_admin"),
            "deletion",
            deletion_id,
            (
                (
                    "due_at",
                    datetime.combine(
                        datetime.now(UTC).astimezone().date(), time(23, 59), tzinfo=ALMATY
                    ).isoformat(),
                ),
            ),
        )
    }
    assert _deletion(soon_user.id).status == "completed"
