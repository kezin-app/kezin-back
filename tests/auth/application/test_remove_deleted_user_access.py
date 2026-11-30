import asyncio
from datetime import UTC, datetime
from uuid import uuid4

from app.modules.auth.application.dto import UserDeletionDto
from app.modules.auth.application.use_cases.remove_deleted_user_access import (
    RemoveDeletedUserAccessUseCase,
)
from tests.auth.fakes import InMemoryAuthRepository, auth_session, staff_credentials

NOW = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)


def test_every_identity_and_session_of_the_user_is_removed() -> None:
    user_id, other = uuid4(), uuid4()
    revoked = auth_session(user_id, revoked_at=NOW)
    staff = auth_session(user_id, kind="staff")
    kept_other = auth_session(other)
    repository = InMemoryAuthRepository(auth_session(user_id), revoked, staff, kept_other)
    repository.identities[("phone", "+77010000001")] = (user_id, None, NOW)
    repository.identities[("google", "google-sub")] = (user_id, "a@example.invalid", NOW)
    repository.identities[("phone", "+77010000002")] = (other, None, NOW)

    removed = asyncio.run(
        RemoveDeletedUserAccessUseCase(repository).execute(
            UserDeletionDto(user_id=user_id, kept_object_ids=frozenset())
        )
    )

    assert (removed.identities, removed.sessions) == (2, 3)
    assert list(repository.sessions) == [kept_other.id]
    assert list(repository.identities) == [("phone", "+77010000002")]


def test_sessions_held_for_auth_are_kept() -> None:
    user_id = uuid4()
    held = auth_session(user_id)
    repository = InMemoryAuthRepository(held, auth_session(user_id))

    removed = asyncio.run(
        RemoveDeletedUserAccessUseCase(repository).execute(
            UserDeletionDto(user_id=user_id, kept_object_ids=frozenset({held.id}))
        )
    )

    assert removed.sessions == 1
    assert list(repository.sessions) == [held.id]


def test_an_unknown_user_removes_nothing() -> None:
    other = auth_session(uuid4())
    repository = InMemoryAuthRepository(other)

    removed = asyncio.run(
        RemoveDeletedUserAccessUseCase(repository).execute(
            UserDeletionDto(user_id=uuid4(), kept_object_ids=frozenset())
        )
    )

    assert (removed.identities, removed.sessions) == (0, 0)
    assert list(repository.sessions) == [other.id]


def test_the_staff_credentials_of_the_user_are_removed_with_the_rest() -> None:
    user_id, other = uuid4(), uuid4()
    repository = InMemoryAuthRepository()
    repository.staff_credentials = {
        user_id: staff_credentials(user_id, email="gone@example.com"),
        other: staff_credentials(other, email="stays@example.com"),
    }

    removed = asyncio.run(
        RemoveDeletedUserAccessUseCase(repository).execute(
            UserDeletionDto(user_id=user_id, kept_object_ids=frozenset())
        )
    )

    assert removed.staff_credentials == 1
    assert list(repository.staff_credentials) == [other]
