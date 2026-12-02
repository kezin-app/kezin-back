"""The admin kit against PostgreSQL, Redis and the real staff token validation (story 13-5)."""

import asyncio
from collections.abc import Generator
from typing import Annotated, Any
from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_access, audit_write
from app.common.admin.idempotency import staff_idempotent
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole, UserRole
from app.common.contracts.audit import AuditAccessInput, AuditActionInput
from app.common.idempotency.dependency import IdempotentRequest
from app.common.idempotency.openapi import IDEMPOTENCY_RESPONSES
from app.core.database import create_engine, create_session_maker
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.public.staff_credential_reader import AuthStaffCredentialReader
from tests.auth.staff_harness import Staff
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, run_db_operation

pytestmark = pytest.mark.integration

PROBE_TABLE = "admin_kit_probe"
PROBE_PATH = "/v1/admin/kit-probe"


class _ProbeAudit:
    """Writes one row per entry into a scratch table on the session it is given."""

    async def record_action(self, session: AsyncSession, entry: AuditActionInput) -> UUID:
        return await self._insert(session, f"action:{entry.action}:{entry.actor.is_emergency}")

    async def record_access(self, session: AsyncSession, entry: AuditAccessInput) -> UUID:
        return await self._insert(session, f"access:{entry.access_kind}:{entry.actor.is_emergency}")

    @staticmethod
    async def _insert(session: AsyncSession, label: str) -> UUID:
        entry_id = uuid4()
        await session.execute(
            text(f"INSERT INTO {PROBE_TABLE} (id, label) VALUES (:id, :label)"),
            {"id": entry_id, "label": label},
        )
        return entry_id


@pytest.fixture()
def probe_table(integration_settings: Any) -> Generator[None]:
    async def create(session: AsyncSession) -> None:
        await session.execute(text(f"DROP TABLE IF EXISTS {PROBE_TABLE}"))
        await session.execute(text(f"CREATE TABLE {PROBE_TABLE} (id uuid PRIMARY KEY, label text)"))
        await session.commit()

    async def drop(session: AsyncSession) -> None:
        await session.execute(text(f"DROP TABLE IF EXISTS {PROBE_TABLE}"))
        await session.commit()

    run_db_operation(create)
    yield
    run_db_operation(drop)


def _probe_labels() -> list[str]:
    async def read(session: AsyncSession) -> list[str]:
        result = await session.execute(text(f"SELECT label FROM {PROBE_TABLE} ORDER BY label"))
        return [row[0] for row in result]

    return run_db_operation(read)


def _principal(staff: Staff) -> StaffPrincipal:
    return StaffPrincipal(staff.user_id, uuid4(), StaffRole(staff.role), 1)


async def _with_context(settings: Any, scenario: Any) -> None:
    engine = create_engine(
        settings.database_url_async, connect_timeout=settings.database_connect_timeout
    )
    try:
        session_maker = create_session_maker(engine)
        async with session_maker() as request_session:
            context = AdminAuditContext(
                service=_ProbeAudit(),  # type: ignore[arg-type]
                session_maker=session_maker,
                credentials=AuthStaffCredentialReader(SqlAlchemyAuthRepository(request_session)),
            )
            await scenario(context, request_session)
    finally:
        await engine.dispose()


def test_an_access_entry_survives_a_request_that_then_fails(
    integration_settings: Any, integration_client: TestClient, probe_table: None
) -> None:
    staff = Staff("admin")

    async def scenario(context: AdminAuditContext, request_session: AsyncSession) -> None:
        await audit_access(
            context,
            _principal(staff),
            access_kind="profile_view",
            object_type="user",
            object_id=uuid4(),
            reason="complaint",
        )
        await request_session.rollback()

    asyncio.run(_with_context(integration_settings, scenario))

    assert _probe_labels() == ["access:profile_view:False"]


def test_a_write_entry_follows_the_callers_transaction(
    integration_settings: Any, integration_client: TestClient, probe_table: None
) -> None:
    staff = Staff("super_admin", is_emergency=True)

    async def write(context: AdminAuditContext, request_session: AsyncSession) -> None:
        await audit_write(
            context,
            request_session,
            _principal(staff),
            action="users.staff.disabled",
            module="users",
            object_type="user",
            object_id=uuid4(),
        )

    async def rolled_back(context: AdminAuditContext, request_session: AsyncSession) -> None:
        await write(context, request_session)
        await request_session.rollback()

    async def committed(context: AdminAuditContext, request_session: AsyncSession) -> None:
        await write(context, request_session)
        await request_session.commit()

    asyncio.run(_with_context(integration_settings, rolled_back))
    assert _probe_labels() == []

    asyncio.run(_with_context(integration_settings, committed))
    assert _probe_labels() == ["action:users.staff.disabled:True"]


# --- the staff idempotency dependency ---------------------------------------------------------


@pytest.fixture()
def probe_client(integration_client: TestClient) -> TestClient:
    router = APIRouter()
    calls: list[UUID] = []
    idempotency = staff_idempotent("admin_kit_probe_write", StaffRole.ADMIN, StaffRole.SUPER_ADMIN)

    @router.post(PROBE_PATH, operation_id="admin_kit_probe_write", responses=IDEMPOTENCY_RESPONSES)
    async def probe(idem: Annotated[IdempotentRequest, Depends(idempotency)]) -> Any:
        calls.append(uuid4())
        return await idem.complete(201, {"calls": len(calls)})

    integration_client.app.include_router(router)  # type: ignore[attr-defined]
    return integration_client


def _sign_in(client: TestClient, role: str) -> dict[str, str]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def test_a_staff_write_replays_its_stored_response(probe_client: TestClient) -> None:
    headers = {**_sign_in(probe_client, "admin"), "Idempotency-Key": str(uuid4())}

    first = probe_client.post(PROBE_PATH, headers=headers)
    replay = probe_client.post(PROBE_PATH, headers=headers)

    assert (first.status_code, first.json()) == (201, {"calls": 1})
    assert (replay.status_code, replay.json()) == (201, {"calls": 1})


def test_the_staff_idempotency_dependency_is_the_role_guard(probe_client: TestClient) -> None:
    key = {"Idempotency-Key": str(uuid4())}

    moderator = probe_client.post(
        PROBE_PATH, headers={**_sign_in(probe_client, "moderator"), **key}
    )
    anonymous = probe_client.post(PROBE_PATH, headers=key)

    assert_error_response(moderator, status=403, error_code="FORBIDDEN")
    assert_error_response(anonymous, status=401, error_code="INVALID_TOKEN")


def test_an_app_user_token_cannot_reach_a_staff_write(
    probe_client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(probe_client, integration_settings, role=UserRole.USER)

    response = probe_client.post(
        PROBE_PATH, headers={**auth_headers(user.access_token), "Idempotency-Key": str(uuid4())}
    )

    assert_error_response(response, status=403, error_code="FORBIDDEN")


def test_a_staff_write_needs_the_idempotency_key(probe_client: TestClient) -> None:
    response = probe_client.post(PROBE_PATH, headers=_sign_in(probe_client, "admin"))

    assert response.status_code == 422
