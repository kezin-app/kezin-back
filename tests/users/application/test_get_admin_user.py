import asyncio
from typing import Any, cast
from uuid import uuid4

import pytest

from app.common.authorization.enums import StaffRole
from app.common.exceptions.base import (
    DependencyUnavailableError,
    ForbiddenError,
    InvalidDependencyStateError,
)
from app.modules.users.application.dto import AdminUserProfileDto
from app.modules.users.application.use_cases.get_admin_user import GetAdminUserUseCase
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import AdminCaseLinkInvalidError, UserNotFoundError
from tests.users.admin_fakes import (
    AdminUserRepositoryFake,
    AuditSpy,
    IdentityReaderFake,
    OpenMattersFake,
    audit_context,
    make_record,
    principal,
)
from tests.users.fakes import (
    AttendanceStatsFake,
    CatalogReaderFake,
    ConsentRepositoryFake,
    MediaReaderFake,
    OrganizerStatsFake,
    ReliabilityReaderFake,
)

PHONE = "+77011234567"


def _open(
    users: AdminUserRepositoryFake,
    role: StaffRole,
    user_id: Any,
    *,
    case_id: Any = None,
    cases: tuple[Any, ...] = (),
    audit: AuditSpy | None = None,
    organizer: OrganizerStatsFake | None = None,
) -> AdminUserProfileDto:
    use_case = GetAdminUserUseCase(
        cast(Any, users),
        cast(Any, ConsentRepositoryFake()),
        cast(Any, IdentityReaderFake(phones={user_id: PHONE})),
        cast(Any, CatalogReaderFake()),
        cast(Any, MediaReaderFake()),
        cast(Any, organizer or OrganizerStatsFake()),
        cast(Any, AttendanceStatsFake()),
        cast(Any, ReliabilityReaderFake()),
        cast(Any, OpenMattersFake(*cases)),
        audit_context(audit or AuditSpy()),
    )
    return asyncio.run(
        use_case.execute(
            principal(role), user_id, access_reason="case_review", case_id=case_id, language="en"
        )
    )


def _users() -> tuple[AdminUserRepositoryFake, Any]:
    record = make_record()
    return AdminUserRepositoryFake({record.user_id: record}), record.user_id


@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.SUPER_ADMIN])
def test_admin_and_super_admin_get_the_full_view(role: StaffRole) -> None:
    users, user_id = _users()

    profile = _open(users, role, user_id)

    assert profile.view == "full"
    assert profile.phone == PHONE
    assert profile.phone_last4 is None
    assert profile.consents == ()


def test_support_gets_the_basic_view_without_consents_or_the_full_phone() -> None:
    users, user_id = _users()

    profile = _open(users, StaffRole.SUPPORT, user_id)

    assert (profile.view, profile.phone, profile.phone_last4, profile.consents) == (
        "basic",
        None,
        "4567",
        None,
    )


def test_a_moderator_without_a_case_gets_the_basic_view() -> None:
    users, user_id = _users()

    assert _open(users, StaffRole.MODERATOR, user_id).view == "basic"


def test_a_moderator_with_a_linked_case_gets_the_case_linked_view() -> None:
    users, user_id = _users()
    case_id = uuid4()
    audit = AuditSpy()

    profile = _open(
        users, StaffRole.MODERATOR, user_id, case_id=case_id, cases=(case_id,), audit=audit
    )

    assert (profile.view, profile.linked_case_id, profile.phone_last4) == (
        "case_linked",
        case_id,
        "4567",
    )
    assert profile.consents == ()
    assert audit.accesses[0].case_id == case_id


def test_a_case_that_does_not_link_is_refused_and_the_entry_is_written_without_it() -> None:
    users, user_id = _users()
    audit = AuditSpy()

    with pytest.raises(AdminCaseLinkInvalidError):
        _open(users, StaffRole.MODERATOR, user_id, case_id=uuid4(), cases=(uuid4(),), audit=audit)

    assert len(audit.accesses) == 1
    assert audit.accesses[0].case_id is None
    assert audit.accesses[0].details == {"case_link": "invalid"}


def test_every_call_writes_one_profile_view_entry_with_the_reason() -> None:
    users, user_id = _users()
    audit = AuditSpy()

    _open(users, StaffRole.ADMIN, user_id, audit=audit)

    assert [(e.access_kind, e.object_type, e.object_id, e.reason) for e in audit.accesses] == [
        ("profile_view", "user", user_id, "case_review")
    ]


def test_the_entry_exists_when_the_user_is_unknown() -> None:
    audit = AuditSpy()

    with pytest.raises(UserNotFoundError):
        _open(AdminUserRepositoryFake(), StaffRole.ADMIN, uuid4(), audit=audit)

    assert len(audit.accesses) == 1


def test_the_entry_exists_when_a_port_fails_after_it() -> None:
    users, user_id = _users()
    audit = AuditSpy()

    with pytest.raises(DependencyUnavailableError):
        _open(
            users, StaffRole.ADMIN, user_id, audit=audit, organizer=OrganizerStatsFake(failing=True)
        )

    assert len(audit.accesses) == 1


def test_a_failing_entry_write_stops_the_read() -> None:
    users, user_id = _users()

    with pytest.raises(RuntimeError, match="audit down"):
        _open(users, StaffRole.ADMIN, user_id, audit=AuditSpy(fail_access=True))


@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.MODERATOR, StaffRole.SUPPORT])
def test_only_a_super_admin_opens_a_staff_profile(role: StaffRole) -> None:
    staff = make_record(role=UserRole.SUPPORT, city_id=None)
    users = AdminUserRepositoryFake({staff.user_id: staff})

    with pytest.raises(ForbiddenError):
        _open(users, role, staff.user_id)


def test_a_staff_profile_has_no_city() -> None:
    staff = make_record(role=UserRole.SUPPORT, city_id=None)
    users = AdminUserRepositoryFake({staff.user_id: staff})

    profile = _open(users, StaffRole.SUPER_ADMIN, staff.user_id)

    assert (profile.role, profile.city) == (UserRole.SUPPORT, None)


def test_a_city_the_catalog_does_not_know_is_a_dependency_state_error() -> None:
    record = make_record(city_id=uuid4())
    users = AdminUserRepositoryFake({record.user_id: record})

    with pytest.raises(InvalidDependencyStateError):
        _open(users, StaffRole.ADMIN, record.user_id)
