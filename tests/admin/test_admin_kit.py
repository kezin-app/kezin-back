"""The admin kit without infrastructure: setup link, paging, audit helpers and the settings
check (admin foundation story 13-5)."""

import asyncio
import inspect
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, select

from app.common.admin.audit import (
    AccessKind,
    AdminAuditContext,
    audit_access,
    audit_actor,
    audit_write,
)
from app.common.admin.paging import (
    admin_paging,
    build_admin_page,
    page_admin_query,
    sort_admin_query,
)
from app.common.admin.setup_link import AdminAppBaseUrlMissingError, SetupLinkBuilder
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.audit import AuditAccessInput, AuditActionInput
from app.common.contracts.staff_credentials import StaffAccountState
from app.common.exceptions.base import ForbiddenError
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.core.config import IntegrationSettingsError, check_admin_app_base_url

TOKEN = "synthetic-token_-AZaz09"


def test_setup_link_is_the_base_the_path_and_the_token() -> None:
    assert SetupLinkBuilder("https://admin.example.test/").build(TOKEN) == (
        f"https://admin.example.test/#/sign-in/password-setup?token={TOKEN}"
    )


def test_setup_link_percent_encodes_a_token() -> None:
    link = SetupLinkBuilder("https://admin.example.test").build("a b&c")

    assert link.endswith("?token=a%20b%26c")


@pytest.mark.parametrize("base_url", [None, ""])
def test_setup_link_needs_a_base_url(base_url: str | None) -> None:
    with pytest.raises(AdminAppBaseUrlMissingError):
        SetupLinkBuilder(base_url).build(TOKEN)


@pytest.mark.parametrize(
    ("base_url", "environment", "accepted"),
    [
        (None, "production", True),
        ("http://localhost:5173", "development", True),
        ("http://localhost:5173", "test", True),
        ("https://admin.example.test", "production", True),
        ("http://admin.example.test", "production", False),
        ("http://admin.example.test", "staging", False),
    ],
)
def test_admin_base_url_must_be_https_outside_development(
    base_url: str | None, environment: str, accepted: bool
) -> None:
    if accepted:
        check_admin_app_base_url(base_url, environment)
    else:
        with pytest.raises(IntegrationSettingsError):
            check_admin_app_base_url(base_url, environment)


# --- paging ------------------------------------------------------------------------------------

_table = Table(
    "kit_rows", MetaData(), Column("id", Integer), Column("name", String), Column("rank", Integer)
)
SORT_COLUMNS = {"name": _table.c.name, "rank": _table.c.rank}


def _params(sort_key: str, method: SortingMethod = SortingMethod.ASC) -> PaginationParams:
    return PaginationParams(sort_key=sort_key, sorting_method=method)


def test_a_listed_sort_key_orders_in_the_requested_direction() -> None:
    ascending = str(sort_admin_query(select(_table), _params("name"), SORT_COLUMNS))
    descending = str(
        sort_admin_query(select(_table), _params("rank", SortingMethod.DESC), SORT_COLUMNS)
    )

    assert "ORDER BY kit_rows.name ASC" in ascending
    assert "ORDER BY kit_rows.rank DESC" in descending


def test_tie_breakers_follow_the_requested_key() -> None:
    statement = sort_admin_query(
        select(_table), _params("name"), SORT_COLUMNS, tie_breakers=(_table.c.id,)
    )

    assert "ORDER BY kit_rows.name ASC, kit_rows.id" in str(statement)


def test_an_unlisted_sort_key_is_refused_with_the_allowed_keys() -> None:
    with pytest.raises(InvalidSortKeyError) as raised:
        sort_admin_query(select(_table), _params("created_at"), SORT_COLUMNS)

    assert raised.value.allowed_sort_keys == ["name", "rank"]


def test_the_default_key_of_a_list_is_not_implicitly_allowed() -> None:
    dependency = admin_paging("created_at")

    with pytest.raises(InvalidSortKeyError):
        sort_admin_query(
            select(_table), dependency(1, 20, SortingMethod.DESC, "created_at"), SORT_COLUMNS
        )


def test_admin_paging_carries_the_default_order_of_its_list() -> None:
    dependency = admin_paging("name", SortingMethod.ASC)
    defaults = {
        parameter.name: parameter.default.default
        for parameter in inspect.signature(dependency).parameters.values()
    }

    assert defaults == {
        "page_number": 1,
        "limit": 20,
        "sorting_method": SortingMethod.ASC,
        "sort_key": "name",
    }


def test_a_page_window_and_its_meta() -> None:
    params = PaginationParams(page_number=3, limit=10)

    window = str(page_admin_query(select(_table), params).compile())
    page = build_admin_page(["a", "b"], params, total_items=25)

    assert "LIMIT" in window and "OFFSET" in window
    assert page.items == ["a", "b"]
    assert (page.pagination.total_pages, page.pagination.has_next) == (3, False)
    assert page.pagination.has_previous is True


# --- audit helpers -----------------------------------------------------------------------------


class _Session:
    def __init__(self) -> None:
        self.committed = False
        self.info: dict[str, Any] = {}

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        return None


class _SessionMaker:
    def __init__(self) -> None:
        self.sessions: list[_Session] = []

    def __call__(self) -> _Session:
        session = _Session()
        self.sessions.append(session)
        return session


class _Audit:
    def __init__(self, *, fail: bool = False) -> None:
        self.actions: list[tuple[Any, AuditActionInput]] = []
        self.accesses: list[tuple[Any, AuditAccessInput, bool]] = []
        self.fail = fail

    async def record_action(self, session: Any, entry: AuditActionInput) -> UUID:
        self.actions.append((session, entry))
        return uuid4()

    async def record_access(self, session: Any, entry: AuditAccessInput) -> UUID:
        if self.fail:
            raise RuntimeError("audit store unavailable")
        self.accesses.append((session, entry, session.committed))
        return uuid4()


class _Credentials:
    def __init__(self, accounts: Mapping[UUID, StaffAccountState]) -> None:
        self._accounts = accounts

    async def get_staff_accounts(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, StaffAccountState]:
        return {
            user_id: self._accounts[user_id] for user_id in user_ids if user_id in self._accounts
        }


def _account(*, is_emergency: bool) -> StaffAccountState:
    return StaffAccountState(
        email="staff@example.test",
        account_state="active",
        is_emergency=is_emergency,
        last_sign_in_at=datetime.now(UTC),
    )


def _principal(role: StaffRole = StaffRole.MODERATOR) -> StaffPrincipal:
    return StaffPrincipal(uuid4(), uuid4(), role, 1)


def _context(
    principal: StaffPrincipal, audit: _Audit, *, is_emergency: bool = False
) -> tuple[AdminAuditContext, _SessionMaker]:
    maker = _SessionMaker()
    context = AdminAuditContext(
        service=audit,  # type: ignore[arg-type]
        session_maker=maker,  # type: ignore[arg-type]
        credentials=_Credentials({principal.user_id: _account(is_emergency=is_emergency)}),
    )
    return context, maker


def test_the_actor_carries_the_principal_and_the_emergency_flag() -> None:
    principal = _principal(StaffRole.SUPER_ADMIN)
    context, _ = _context(principal, _Audit(), is_emergency=True)

    actor = asyncio.run(audit_actor(context, principal))

    assert (actor.actor_kind, actor.actor_id, actor.actor_role) == (
        "staff",
        principal.user_id,
        "super_admin",
    )
    assert (actor.session_id, actor.is_emergency) == (principal.session_id, True)


def test_a_principal_without_credentials_is_refused() -> None:
    principal = _principal()
    context = AdminAuditContext(
        service=_Audit(),  # type: ignore[arg-type]
        session_maker=_SessionMaker(),  # type: ignore[arg-type]
        credentials=_Credentials({}),
    )

    with pytest.raises(ForbiddenError):
        asyncio.run(audit_actor(context, principal))


def test_audit_write_uses_the_callers_session_and_does_not_commit() -> None:
    principal = _principal()
    audit = _Audit()
    context, maker = _context(principal, audit)
    caller = _Session()
    object_id = uuid4()

    asyncio.run(
        audit_write(
            context,
            caller,  # type: ignore[arg-type]
            principal,
            action="users.staff.disabled",
            module="users",
            object_type="user",
            object_id=object_id,
            reason="left the team",
        )
    )

    ((session, entry),) = audit.actions
    assert session is caller and not caller.committed and not maker.sessions
    assert (entry.action, entry.module, entry.object_id, entry.reason) == (
        "users.staff.disabled",
        "users",
        object_id,
        "left the team",
    )
    assert dict(entry.details) == {}


def test_audit_access_commits_in_its_own_session_after_the_write() -> None:
    principal = _principal()
    audit = _Audit()
    context, maker = _context(principal, audit)

    asyncio.run(
        audit_access(
            context,
            principal,
            access_kind="profile_view",
            object_type="user",
            object_id=uuid4(),
            reason="complaint 7",
        )
    )

    ((session, entry, committed_before),) = audit.accesses
    assert maker.sessions == [session] and session.committed and not committed_before
    assert (entry.access_kind, entry.reason) == ("profile_view", "complaint 7")


def test_a_failed_access_write_aborts_the_read() -> None:
    principal = _principal()
    context, maker = _context(principal, _Audit(fail=True))

    with pytest.raises(RuntimeError):
        asyncio.run(
            audit_access(
                context,
                principal,
                access_kind="phone_search",
                object_type="user",
                object_id=None,
                reason=None,
            )
        )

    assert not maker.sessions[0].committed


def test_the_access_kinds_equal_the_contract_literal() -> None:
    contract_kinds = get_args(AuditAccessInput.__dataclass_fields__["access_kind"].type)

    assert set(get_args(AccessKind)) == set(contract_kinds)
