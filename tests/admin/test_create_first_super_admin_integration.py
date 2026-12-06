"""The first-super-admin command against PostgreSQL and the real sign-in (story 13-5)."""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.common.admin.setup_link import AdminAppBaseUrlMissingError, SetupLinkBuilder
from app.common.contracts.staff_credentials import StaffEmailTaken
from app.core.database import create_engine, create_session_maker
from app.core.dependencies import build_event_registry, get_worker_access_state_store
from app.core.outbox.store import OutboxStore
from app.modules.auth.infrastructure.integrations.opaque_setup_token_generator import (
    OpaqueSetupTokenGenerator,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthStaffCredentialModel
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.public.staff_credential_service import AuthStaffCredentialService
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.integration_helpers import app_profile_fields, run_db_operation
from tool.local.create_first_super_admin import (
    CreatedStaff,
    StaffSeed,
    SuperAdminExistsError,
    create_first_super_admin,
    print_setup_links,
)

pytestmark = pytest.mark.integration

BASE_URL = "https://admin.example.com"
PASSWORD = "synthetic-first-password-1"
FOUNDER = StaffSeed("founder@example.com", "Founder", False)
TRUSTED = StaffSeed("trusted@example.com", "Trusted person", True)


def _run_command(
    settings: Any, seeds: list[StaffSeed], *, base_url: str | None = BASE_URL
) -> list[CreatedStaff]:
    async def command() -> list[CreatedStaff]:
        engine = create_engine(
            settings.database_url_async, connect_timeout=settings.database_connect_timeout
        )
        try:
            events = build_event_registry()
            credentials = AuthStaffCredentialService(
                repository_for=SqlAlchemyAuthRepository,
                outbox_for=lambda session: OutboxStore(session, events),
                access_state=get_worker_access_state_store(),
                setup_tokens=OpaqueSetupTokenGenerator(),
            )
            return await create_first_super_admin(
                create_session_maker(engine), credentials, SetupLinkBuilder(base_url), seeds
            )
        finally:
            await engine.dispose()

    return asyncio.run(command())


def _staff_rows() -> list[tuple[str, str, bool]]:
    async def read(session) -> list[tuple[str, str, bool]]:
        result = await session.execute(
            select(
                UserModel.role,
                AuthStaffCredentialModel.email,
                AuthStaffCredentialModel.is_emergency,
            )
            .join(AuthStaffCredentialModel, AuthStaffCredentialModel.user_id == UserModel.id)
            .order_by(AuthStaffCredentialModel.email)
        )
        return [tuple(row) for row in result]

    return run_db_operation(read)


def _token(created: CreatedStaff) -> str:
    return parse_qs(urlparse(urlparse(created.setup_url).fragment).query)["token"][0]


def test_the_first_super_admin_sets_a_password_from_the_link_and_signs_in(
    integration_settings: Any, integration_client: TestClient
) -> None:
    (created,) = _run_command(integration_settings, [FOUNDER])

    assert created.setup_url.startswith(f"{BASE_URL}/#/sign-in/password-setup?token=")
    assert _staff_rows() == [("super_admin", "founder@example.com", False)]
    setup = integration_client.post(
        "/v1/admin/auth/password-setup", json={"setup_token": _token(created), "password": PASSWORD}
    )
    assert setup.status_code == 200
    signed_in = integration_client.post(
        "/v1/admin/auth/sign-in", json={"email": "founder@example.com", "password": PASSWORD}
    )
    assert signed_in.status_code == 200
    me = integration_client.get(
        "/v1/admin/auth/me",
        headers={"Authorization": f"Bearer {signed_in.json()['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["staff"]["role"] == "super_admin"


def test_the_emergency_account_is_created_with_the_first_super_admin(
    integration_settings: Any, integration_client: TestClient
) -> None:
    created = _run_command(integration_settings, [FOUNDER, TRUSTED])

    assert [item.is_emergency for item in created] == [False, True]
    assert _staff_rows() == [
        ("super_admin", "founder@example.com", False),
        ("super_admin", "trusted@example.com", True),
    ]


def test_the_command_refuses_while_a_super_admin_exists(
    integration_settings: Any, integration_client: TestClient
) -> None:
    _run_command(integration_settings, [FOUNDER])

    with pytest.raises(SuperAdminExistsError):
        _run_command(integration_settings, [StaffSeed("second@example.com", "Second", False)])

    assert _staff_rows() == [("super_admin", "founder@example.com", False)]


def test_a_super_admin_row_without_credentials_also_blocks_the_command(
    integration_settings: Any, integration_client: TestClient
) -> None:
    async def seed(session) -> None:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=uuid4(),
                role="super_admin",
                status="active",
                authorization_version=1,
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()

    run_db_operation(seed)

    with pytest.raises(SuperAdminExistsError):
        _run_command(integration_settings, [FOUNDER])


def test_a_taken_email_or_a_missing_base_url_writes_nothing(
    integration_settings: Any, integration_client: TestClient
) -> None:
    with pytest.raises(StaffEmailTaken):
        _run_command(integration_settings, [FOUNDER, StaffSeed("FOUNDER@example.com", "Dup", True)])
    with pytest.raises(AdminAppBaseUrlMissingError):
        _run_command(integration_settings, [FOUNDER], base_url=None)

    async def count(session) -> int:
        return await session.scalar(select(func.count()).select_from(UserModel))

    assert run_db_operation(count) == 0
    assert _staff_rows() == []


def test_the_link_is_printed_once_and_never_logged(
    integration_settings: Any,
    integration_client: TestClient,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        created = _run_command(integration_settings, [FOUNDER])
        print_setup_links(created)

    token = _token(created[0])
    assert capsys.readouterr().out.count(token) == 1
    assert token not in caplog.text
