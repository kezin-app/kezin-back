"""A staff account seeded into the integration database, shared by the staff API tests."""

import asyncio
from datetime import UTC, datetime
from functools import cache
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.core.outbox.models import OutboxEventModel
from app.modules.auth.infrastructure.integrations.bcrypt_staff_password_hasher import (
    BcryptStaffPasswordHasher,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import (
    AuthSessionModel,
    AuthStaffCredentialModel,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.integration_helpers import app_profile_fields, run_db_operation

SIGN_IN = "/v1/admin/auth/sign-in"
PASSWORD = "synthetic-staff-password-1"
# The cheapest cost bcrypt allows: a sign-in at the production cost takes about 0.25 s.
TEST_BCRYPT_ROUNDS = 4


@cache
def cheap_password_hasher() -> BcryptStaffPasswordHasher:
    return BcryptStaffPasswordHasher(rounds=TEST_BCRYPT_ROUNDS)


@cache
def stored_hash() -> str:
    return asyncio.run(cheap_password_hasher().hash(PASSWORD))


class Staff:
    """A staff account seeded with a users row and credentials that already hold a password."""

    def __init__(self, role: str = "admin", **credentials: Any) -> None:
        self.user_id = uuid4()
        self.email = f"staff-{self.user_id.hex[:8]}@example.com"
        self.role = role
        self.display_name = "Anna Admin"
        values: dict[str, Any] = {
            "password_hash": stored_hash(),
            "password_set_at": datetime.now(UTC),
            "failed_attempts": 0,
        }
        values.update(credentials)

        async def command(session) -> None:
            session.add(
                UserModel(
                    **{**app_profile_fields(), "display_name": self.display_name},
                    id=self.user_id,
                    role=role,
                    status="active",
                    authorization_version=1,
                    created_at=datetime.now(UTC),
                )
            )
            await session.flush()
            session.add(AuthStaffCredentialModel(user_id=self.user_id, email=self.email, **values))
            await session.commit()

        run_db_operation(command)

    def credentials(self) -> AuthStaffCredentialModel:
        async def query(session) -> AuthStaffCredentialModel:
            return await session.get(AuthStaffCredentialModel, self.user_id)

        return run_db_operation(query)

    def update_credentials(self, **values: Any) -> None:
        async def command(session) -> None:
            await session.execute(
                update(AuthStaffCredentialModel)
                .where(AuthStaffCredentialModel.user_id == self.user_id)
                .values(**values)
            )
            await session.commit()

        run_db_operation(command)

    def sessions(self) -> list[AuthSessionModel]:
        async def query(session) -> list[AuthSessionModel]:
            result = await session.execute(
                select(AuthSessionModel)
                .where(AuthSessionModel.user_id == self.user_id)
                .order_by(AuthSessionModel.created_at, AuthSessionModel.id)
            )
            return list(result.scalars())

        return run_db_operation(query)

    def events(self, name: str) -> list[dict[str, Any]]:
        async def query(session) -> list[dict[str, Any]]:
            result = await session.execute(
                select(OutboxEventModel.payload).where(OutboxEventModel.name == name)
            )
            return [dict(p) for p in result.scalars() if p["user_id"] == str(self.user_id)]

        return run_db_operation(query)

    def sign_in(self, client: TestClient, password: str = PASSWORD, *, email: str | None = None):  # type: ignore[no-untyped-def]
        return client.post(
            SIGN_IN,
            headers={"Accept-Language": "en"},
            json={"email": email or self.email, "password": password},
        )
