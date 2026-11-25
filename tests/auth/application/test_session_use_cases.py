"""Sign-out, the sessions list and ending one session (story 2-3) on in-memory doubles."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.modules.auth.application.use_cases.list_sessions import ListSessionsUseCase
from app.modules.auth.application.use_cases.revoke_session import RevokeSessionUseCase
from app.modules.auth.application.use_cases.sign_out import SignOutUseCase
from app.modules.auth.domain.entities import AuthSession
from app.modules.auth.domain.exceptions import SessionNotFoundError
from tests.access_state import AccessStateStoreSpy
from tests.auth.fakes import InMemoryAuthRepository, OutboxSpy, UnitOfWorkSpy, auth_session

NOW = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)


class World:
    def __init__(self, sessions_of_user: int = 2) -> None:
        self.user_id = uuid4()
        self.other_user_id = uuid4()
        self.sessions = [
            replace(
                auth_session(self.user_id, expires_at=NOW + timedelta(days=10)),
                created_at=NOW - timedelta(days=index + 1),
                last_active_at=NOW - timedelta(hours=10 - index),
            )
            for index in range(sessions_of_user)
        ]
        self.foreign = auth_session(self.other_user_id, expires_at=NOW + timedelta(days=10))
        self.repository = InMemoryAuthRepository(*self.sessions, self.foreign)
        self.outbox = OutboxSpy()
        self.access_state = AccessStateStoreSpy()
        self.unit_of_work = UnitOfWorkSpy()

    @property
    def current(self) -> AuthSession:
        return self.sessions[0]

    def row(self, session_id: UUID) -> AuthSession:
        return self.repository.sessions[session_id]

    def sign_out(self, scope: str) -> None:
        use_case = SignOutUseCase(
            self.repository,
            self.outbox,
            self.access_state,
            self.unit_of_work,
            clock=lambda: NOW,
        )
        asyncio.run(use_case.execute(self.user_id, self.current.id, scope))  # type: ignore[arg-type]

    def revoke(self, session_id: UUID) -> None:
        use_case = RevokeSessionUseCase(
            self.repository,
            self.outbox,
            self.access_state,
            self.unit_of_work,
            clock=lambda: NOW,
        )
        asyncio.run(use_case.execute(self.user_id, self.current.id, session_id))

    def list(self, **request: object):
        use_case = ListSessionsUseCase(self.repository, clock=lambda: NOW)
        return asyncio.run(
            use_case.execute(self.user_id, self.current.id, BaseListRequest.model_validate(request))
        )


# --- sign-out --------------------------------------------------------------------------------


def test_sign_out_on_this_device_revokes_only_the_current_session() -> None:
    world = World()

    world.sign_out("this_device")

    current = world.row(world.current.id)
    assert current.revoked_at == NOW
    assert current.revoke_reason == "sign_out"
    assert current.revoked_by_session_id is None
    assert world.row(world.sessions[1].id).revoked_at is None
    (event,) = world.outbox.events
    assert event.name == "auth.session.revoked"
    assert event.payload == {
        "user_id": world.user_id,
        "session_id": world.current.id,
        "revoked_by_session_id": None,
        "reason": "sign_out",
        "at": NOW,
    }
    assert world.access_state.marked_revoked == [world.current.id]
    assert world.unit_of_work.commits == 1


def test_sign_out_on_all_devices_revokes_every_session_of_the_user_with_one_event_each() -> None:
    world = World(sessions_of_user=3)

    world.sign_out("all_devices")

    own_ids = sorted(session.id for session in world.sessions)
    for session_id in own_ids:
        row = world.row(session_id)
        assert row.revoke_reason == "sign_out"
        assert row.revoked_by_session_id == world.current.id
    assert world.row(world.foreign.id).revoked_at is None
    assert [event.payload["session_id"] for event in world.outbox.events] == own_ids
    assert {event.payload["revoked_by_session_id"] for event in world.outbox.events} == {
        world.current.id
    }
    assert world.access_state.marked_revoked == own_ids
    assert world.repository.locked_users == [world.user_id]


def test_sign_out_on_all_devices_skips_sessions_revoked_before() -> None:
    world = World(sessions_of_user=2)
    revoked_id = world.sessions[1].id
    world.repository.sessions[revoked_id] = replace(
        world.sessions[1], revoked_at=NOW - timedelta(days=1), revoke_reason="sign_out"
    )

    world.sign_out("all_devices")

    assert [event.payload["session_id"] for event in world.outbox.events] == [world.current.id]
    assert world.row(revoked_id).revoked_at == NOW - timedelta(days=1)


def test_sign_out_on_all_devices_leaves_expired_and_staff_sessions_alone() -> None:
    world = World(sessions_of_user=3)
    expired, staff = world.sessions[1], world.sessions[2]
    world.repository.sessions[expired.id] = replace(expired, expires_at=NOW)
    world.repository.sessions[staff.id] = replace(staff, kind="staff")

    world.sign_out("all_devices")

    assert world.row(expired.id).revoked_at is None
    assert world.row(staff.id).revoked_at is None
    assert [event.payload["session_id"] for event in world.outbox.events] == [world.current.id]
    assert world.access_state.marked_revoked == [world.current.id]


class FailingCommit(UnitOfWorkSpy):
    async def commit(self) -> None:
        await super().commit()
        raise RuntimeError("commit failed")


@pytest.mark.parametrize("operation", ["sign_out", "revoke"])
def test_tombstone_is_written_before_a_failing_commit_and_the_error_propagates(
    operation: str,
) -> None:
    world = World()
    world.unit_of_work = FailingCommit()

    with pytest.raises(RuntimeError, match="commit failed"):
        if operation == "sign_out":
            world.sign_out("this_device")
        else:
            world.revoke(world.sessions[1].id)

    target = world.current.id if operation == "sign_out" else world.sessions[1].id
    assert world.access_state.marked_revoked == [target]
    assert world.unit_of_work.commits == 1
    assert world.unit_of_work.rollbacks == 1


# --- ending one session ----------------------------------------------------------------------


def test_revoking_another_session_of_the_caller_names_the_current_session() -> None:
    world = World()
    other = world.sessions[1]

    world.revoke(other.id)

    row = world.row(other.id)
    assert row.revoke_reason == "revoked_by_user"
    assert row.revoked_by_session_id == world.current.id
    assert world.row(world.current.id).revoked_at is None
    (event,) = world.outbox.events
    assert event.payload["reason"] == "revoked_by_user"
    assert event.payload["revoked_by_session_id"] == world.current.id
    assert world.access_state.marked_revoked == [other.id]


def test_revoking_the_current_session_equals_sign_out_on_this_device() -> None:
    world = World()

    world.revoke(world.current.id)

    row = world.row(world.current.id)
    assert row.revoke_reason == "sign_out"
    assert row.revoked_by_session_id is None


@pytest.mark.parametrize("target", ["unknown", "foreign", "revoked", "expired", "staff"])
def test_revoking_a_session_that_is_not_an_active_one_of_the_caller_is_not_found(
    target: str,
) -> None:
    world = World()
    other = world.sessions[1]
    if target == "unknown":
        session_id = uuid4()
    elif target == "foreign":
        session_id = world.foreign.id
    elif target == "revoked":
        session_id = other.id
        world.repository.sessions[other.id] = replace(other, revoked_at=NOW - timedelta(hours=1))
    elif target == "expired":
        session_id = other.id
        world.repository.sessions[other.id] = replace(other, expires_at=NOW)
    else:
        session_id = other.id
        world.repository.sessions[other.id] = replace(other, kind="staff")

    with pytest.raises(SessionNotFoundError):
        world.revoke(session_id)

    assert world.row(world.foreign.id).revoked_at is None
    assert world.outbox.events == []
    assert world.unit_of_work.commits == 0
    assert world.unit_of_work.rollbacks == 1


# --- sessions list ---------------------------------------------------------------------------


def test_list_has_only_the_active_sessions_of_the_caller_and_marks_the_current_one() -> None:
    world = World(sessions_of_user=4)
    revoked, expired, staff = world.sessions[1], world.sessions[2], world.sessions[3]
    world.repository.sessions[revoked.id] = replace(revoked, revoked_at=NOW)
    world.repository.sessions[expired.id] = replace(expired, expires_at=NOW)
    world.repository.sessions[staff.id] = replace(staff, kind="staff")

    page = world.list()

    (item,) = page.items
    assert item.session_id == world.current.id
    assert item.is_current is True
    assert item.platform == "ios"
    assert item.device_label == "iPhone"
    assert item.app_version == "1.0.0"
    assert page.pagination.total_items == 1


@pytest.mark.parametrize(
    ("sort_key", "sorting_method", "expected_order"),
    [
        ("created_at", "desc", [0, 1, 2]),
        ("created_at", "asc", [2, 1, 0]),
        ("last_active_at", "desc", [2, 1, 0]),
        ("last_active_at", "asc", [0, 1, 2]),
    ],
)
def test_list_sorts_by_the_allowed_keys(
    sort_key: str, sorting_method: str, expected_order: list[int]
) -> None:
    world = World(sessions_of_user=3)

    page = world.list(sort_key=sort_key, sorting_method=sorting_method)

    assert [item.session_id for item in page.items] == [
        world.sessions[index].id for index in expected_order
    ]
    assert [item.is_current for item in page.items] == [index == 0 for index in expected_order]


def test_list_pages_with_the_platform_pagination() -> None:
    world = World(sessions_of_user=3)

    page = world.list(page_number=2, limit=2, sorting_method=SortingMethod.DESC)

    assert [item.session_id for item in page.items] == [world.sessions[2].id]
    assert page.pagination.total_items == 3
    assert page.pagination.total_pages == 2
    assert page.pagination.has_previous is True
    assert page.pagination.has_next is False


def test_list_refuses_another_sort_key() -> None:
    world = World()

    with pytest.raises(InvalidSortKeyError):
        world.list(sort_key="platform")
