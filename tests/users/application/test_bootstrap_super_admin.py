import asyncio
import logging
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.modules.users.application.use_cases.bootstrap_super_admin import (
    BootstrapSuperAdminUseCase,
)
from app.modules.users.domain.entities import User
from app.modules.users.domain.enums import UserRole, UserStatus
from tests.access_state import AccessStateStoreSpy


class UserRepositoryFake:
    def __init__(self, user: User) -> None:
        self.user = user
        self.requested_emails: list[str] = []
        self.updated_roles: list[UserRole] = []
        self.created_roles: list[UserRole] = []

    async def get_or_create(self, email: str, _now: datetime, role: UserRole) -> User:
        self.requested_emails.append(email)
        self.created_roles.append(role)
        return self.user

    async def update_role(self, _user_id, role: UserRole) -> User:
        self.updated_roles.append(role)
        self.user = replace(
            self.user,
            role=role,
            authorization_version=self.user.authorization_version + 1,
        )
        return self.user


class UnitOfWorkSpy:
    def __init__(self, events: list[str] | None = None) -> None:
        self.commits = 0
        self.rollbacks = 0
        self.events = events if events is not None else []

    async def commit(self) -> None:
        self.commits += 1
        self.events.append("commit")

    async def rollback(self) -> None:
        self.rollbacks += 1


def make_user(role: UserRole) -> User:
    return User(
        id=uuid4(),
        email="bootstrap@example.com",
        role=role,
        status=UserStatus.ACTIVE,
        is_verified=False,
        created_at=datetime.now(UTC),
    )


def test_bootstrap_promotes_user_and_normalizes_email() -> None:
    repository = UserRepositoryFake(make_user(UserRole.USER))
    unit_of_work = UnitOfWorkSpy()

    result = asyncio.run(
        BootstrapSuperAdminUseCase(repository, AccessStateStoreSpy(), unit_of_work).execute(
            "  Initial.Admin@Example.COM ",
        )
    )

    assert result.role == UserRole.SUPER_ADMIN
    assert repository.requested_emails == ["initial.admin@example.com"]
    assert repository.created_roles == [UserRole.SUPER_ADMIN]
    assert repository.updated_roles == [UserRole.SUPER_ADMIN]
    assert unit_of_work.commits == 1
    assert unit_of_work.rollbacks == 0


def test_bootstrap_is_idempotent_for_existing_super_admin() -> None:
    repository = UserRepositoryFake(make_user(UserRole.SUPER_ADMIN))
    unit_of_work = UnitOfWorkSpy()

    result = asyncio.run(
        BootstrapSuperAdminUseCase(repository, AccessStateStoreSpy(), unit_of_work).execute(
            "initial.admin@example.com",
        )
    )

    assert result.role == UserRole.SUPER_ADMIN
    assert repository.updated_roles == []
    assert unit_of_work.commits == 1
    assert unit_of_work.rollbacks == 0


class OrderedAccessState(AccessStateStoreSpy):
    def __init__(self, events: list[str], *, fails: bool = False) -> None:
        super().__init__()
        self.events = events
        self.fails = fails

    async def set_authorization_version(self, user_id: UUID, version: int) -> None:
        self.events.append(f"version {version}")
        if self.fails:
            raise ConnectionError("synthetic redis outage")
        await super().set_authorization_version(user_id, version)


def test_a_promotion_writes_the_version_after_the_commit() -> None:
    events: list[str] = []
    repository = UserRepositoryFake(make_user(UserRole.USER))

    asyncio.run(
        BootstrapSuperAdminUseCase(
            repository, OrderedAccessState(events), UnitOfWorkSpy(events)
        ).execute("initial.admin@example.com")
    )

    assert events == ["commit", "version 2"]


def test_a_failed_version_write_after_the_commit_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    events: list[str] = []
    repository = UserRepositoryFake(make_user(UserRole.USER))

    with caplog.at_level(logging.WARNING):
        result = asyncio.run(
            BootstrapSuperAdminUseCase(
                repository, OrderedAccessState(events, fails=True), UnitOfWorkSpy(events)
            ).execute("initial.admin@example.com")
        )

    assert result.role == UserRole.SUPER_ADMIN
    assert any(
        record.getMessage().startswith("authorization_version_write_failed")
        for record in caplog.records
    )
