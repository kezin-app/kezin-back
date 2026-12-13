import asyncio
from typing import Any, cast
from uuid import uuid4

import pytest

from app.common.authorization.enums import StaffRole
from app.common.contracts.event_facts import EventFacts
from app.common.exceptions.base import ForbiddenError
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.modules.users.application.dto import AdminUserPageDto, AdminUserSearchQuery
from app.modules.users.application.use_cases.list_admin_users import ListAdminUsersUseCase
from app.modules.users.domain.enums import UserRole, UserStatus
from app.modules.users.domain.exceptions import SearchQueryInvalidError
from tests.users.admin_fakes import (
    AdminUserRepositoryFake,
    AuditSpy,
    IdentityReaderFake,
    audit_context,
    make_record,
    principal,
)
from tests.users.fakes import EmptyMembershipsFake, MediaReaderFake


class _Events:
    def __init__(self, organizer_id: Any = None) -> None:
        self.organizer_id = organizer_id

    async def get_event(self, event_id: Any) -> Any:
        if self.organizer_id is None:
            return None
        return cast(EventFacts, type("Event", (), {"organizer_id": self.organizer_id})())


class _Memberships(EmptyMembershipsFake):
    def __init__(self, joined: list[Any]) -> None:
        self.joined = joined

    async def list_joined_user_ids(self, event_id: Any) -> list[Any]:
        return self.joined


def _query(text: str | None = None, **values: Any) -> AdminUserSearchQuery:
    fields: dict[str, Any] = {
        "query": text,
        "search_by": "auto",
        "statuses": (),
        "staff": False,
        "offset": 0,
        "limit": 20,
        "sort_key": "created_at",
        "sorting_method": SortingMethod.DESC,
    }
    fields.update(values)
    return AdminUserSearchQuery(**fields)


def _list(
    users: AdminUserRepositoryFake,
    query: AdminUserSearchQuery,
    *,
    role: StaffRole = StaffRole.SUPPORT,
    identities: IdentityReaderFake | None = None,
    events: _Events | None = None,
    memberships: _Memberships | None = None,
    audit: AuditSpy | None = None,
) -> AdminUserPageDto:
    use_case = ListAdminUsersUseCase(
        cast(Any, users),
        cast(Any, identities or IdentityReaderFake()),
        cast(Any, MediaReaderFake()),
        cast(Any, events or _Events()),
        cast(Any, memberships or _Memberships([])),
        audit_context(audit or AuditSpy()),
    )
    return asyncio.run(use_case.execute(principal(role), query))


def test_a_list_row_carries_the_last_four_digits_only() -> None:
    record = make_record()
    users = AdminUserRepositoryFake({record.user_id: record})

    page = _list(
        users, _query(), identities=IdentityReaderFake(phones={record.user_id: "+77011234567"})
    )

    assert [(item.user_id, item.phone_last4) for item in page.items] == [(record.user_id, "4567")]
    assert page.total_items == 1


def test_a_phone_search_finds_the_user_and_writes_a_masked_access_entry() -> None:
    record = make_record()
    users = AdminUserRepositoryFake({record.user_id: record})
    audit = AuditSpy()

    page = _list(
        users,
        _query("+77011234567"),
        identities=IdentityReaderFake(phones={record.user_id: "+77011234567"}),
        audit=audit,
    )

    assert [item.user_id for item in page.items] == [record.user_id]
    assert [(entry.access_kind, entry.object_id) for entry in audit.accesses] == [
        ("phone_search", None)
    ]
    assert audit.accesses[0].reason == "***4567"
    assert audit.accesses[0].details == {"masked_phone": "***4567"}
    assert "77011234567" not in repr(audit.accesses[0])


def test_an_unknown_phone_is_an_empty_page_and_still_logged() -> None:
    audit = AuditSpy()

    page = _list(AdminUserRepositoryFake(), _query("+77019999999"), audit=audit)

    assert page.items == ()
    assert len(audit.accesses) == 1


def test_other_searches_write_no_access_entry() -> None:
    record = make_record()
    users = AdminUserRepositoryFake({record.user_id: record})
    audit = AuditSpy()

    _list(users, _query("Anna"), audit=audit)
    _list(users, _query(str(record.user_id)), audit=audit)

    assert audit.accesses == []
    assert users.searches[0].display_name == "Anna"
    assert users.searches[1].user_ids == (record.user_id,)


def test_an_event_search_lists_the_organizer_and_the_joined_participants() -> None:
    organizer, joined = uuid4(), uuid4()
    users = AdminUserRepositoryFake()

    _list(
        users,
        _query(str(uuid4()), search_by="event_id"),
        events=_Events(organizer),
        memberships=_Memberships([joined, organizer]),
    )

    assert users.searches[0].user_ids == (organizer, joined)


def test_an_automatic_search_reads_a_uuid_no_user_has_as_an_event_id() -> None:
    organizer, joined = uuid4(), uuid4()
    users = AdminUserRepositoryFake()
    audit = AuditSpy()

    _list(
        users,
        _query(str(uuid4())),
        events=_Events(organizer),
        memberships=_Memberships([joined]),
        audit=audit,
    )

    assert users.searches[0].user_ids == (organizer, joined)
    assert audit.accesses == []


def test_an_automatic_search_takes_the_user_before_the_event() -> None:
    record = make_record()
    users = AdminUserRepositoryFake({record.user_id: record})

    _list(users, _query(str(record.user_id)), events=_Events(uuid4()))

    assert users.searches[0].user_ids == (record.user_id,)


def test_a_user_id_search_never_falls_back_to_the_event() -> None:
    unknown = uuid4()
    users = AdminUserRepositoryFake()

    _list(users, _query(str(unknown), search_by="user_id"), events=_Events(uuid4()))

    assert users.searches[0].user_ids == (unknown,)


def test_an_unknown_event_is_an_empty_page() -> None:
    users = AdminUserRepositoryFake()

    page = _list(users, _query(str(uuid4()), search_by="event_id"))

    assert page.items == ()
    assert users.searches == []


def test_a_text_that_does_not_fit_its_mode_is_refused_before_any_entry() -> None:
    audit = AuditSpy()

    with pytest.raises(SearchQueryInvalidError):
        _list(AdminUserRepositoryFake(), _query("87011234567", search_by="phone"), audit=audit)

    assert audit.accesses == []


def test_a_sort_key_outside_the_list_is_refused_before_any_entry() -> None:
    audit = AuditSpy()

    with pytest.raises(InvalidSortKeyError):
        _list(
            AdminUserRepositoryFake(),
            _query("+77011234567", sort_key="phone"),
            audit=audit,
        )

    assert audit.accesses == []


@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.MODERATOR, StaffRole.SUPPORT])
def test_only_a_super_admin_lists_staff(role: StaffRole) -> None:
    with pytest.raises(ForbiddenError):
        _list(AdminUserRepositoryFake(), _query(staff=True), role=role)


def test_a_super_admin_lists_staff_rows() -> None:
    staff = make_record(role=UserRole.MODERATOR, city_id=None)
    users = AdminUserRepositoryFake({staff.user_id: staff, make_record().user_id: make_record()})

    page = _list(
        users, _query(staff=True, statuses=(UserStatus.ACTIVE,)), role=StaffRole.SUPER_ADMIN
    )

    assert [(item.user_id, item.role) for item in page.items] == [
        (staff.user_id, UserRole.MODERATOR)
    ]
    assert users.searches[0].statuses == (UserStatus.ACTIVE,)
