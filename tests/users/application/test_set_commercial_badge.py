import asyncio
from typing import Any, cast

import pytest

from app.common.authorization.enums import StaffRole
from app.modules.users.application.dto import AdminCommercialBadgeDto
from app.modules.users.application.use_cases.set_commercial_badge import SetCommercialBadgeUseCase
from app.modules.users.domain.enums import CommercialSetBy, UserRole
from app.modules.users.domain.exceptions import UserNotFoundError
from tests.users.admin_fakes import DB_SESSION, NOW, AuditSpy, audit_context, principal
from tests.users.fakes import OutboxSpy, ProfileRepositoryFake, UnitOfWorkSpy, make_app_profile


def _run(
    profiles: ProfileRepositoryFake,
    user_id: Any,
    is_commercial: bool,
    *,
    audit: AuditSpy | None = None,
    outbox: OutboxSpy | None = None,
    unit_of_work: UnitOfWorkSpy | None = None,
) -> AdminCommercialBadgeDto:
    use_case = SetCommercialBadgeUseCase(
        cast(Any, profiles),
        cast(Any, outbox or OutboxSpy()),
        audit_context(audit or AuditSpy()),
        DB_SESSION,
        cast(Any, unit_of_work or UnitOfWorkSpy()),
        clock=lambda: NOW,
    )
    return asyncio.run(
        use_case.execute(principal(StaffRole.MODERATOR), user_id, is_commercial, "Sells tickets")
    )


def test_setting_the_badge_stores_the_moderator_emits_and_audits_last() -> None:
    profile = make_app_profile()
    profiles = ProfileRepositoryFake(profile)
    audit, outbox, unit = AuditSpy(), OutboxSpy(), UnitOfWorkSpy()

    result = _run(profiles, profile.user_id, True, audit=audit, outbox=outbox, unit_of_work=unit)

    assert result == AdminCommercialBadgeDto(profile.user_id, True, CommercialSetBy.MODERATOR, NOW)
    [write] = profiles.commercial_writes
    assert (write.is_commercial, write.set_by, write.set_at) == (
        True,
        CommercialSetBy.MODERATOR,
        NOW,
    )
    [event] = outbox.events
    assert event.name == "users.user.commercial_changed"
    assert (event.payload["is_commercial"], event.payload["set_by"]) == (True, "moderator")
    [entry] = audit.actions
    assert (entry.action, entry.object_id, entry.reason) == (
        "users.commercial_badge.set",
        profile.user_id,
        "Sells tickets",
    )
    assert (unit.commits, unit.rollbacks) == (1, 0)


def test_clearing_the_badge_leaves_no_setter() -> None:
    profile = make_app_profile(is_commercial=True, commercial_set_by=CommercialSetBy.MODERATOR)
    profiles = ProfileRepositoryFake(profile)
    outbox = OutboxSpy()

    result = _run(profiles, profile.user_id, False, outbox=outbox)

    assert result == AdminCommercialBadgeDto(profile.user_id, False, None, None)
    assert profiles.commercial_clears == [profile.user_id]
    assert profiles.commercial_writes == []
    assert [event.payload["set_by"] for event in outbox.events] == ["moderator"]


def test_a_request_that_changes_nothing_writes_nothing() -> None:
    profile = make_app_profile(is_commercial=True, commercial_set_by=CommercialSetBy.MODERATOR)
    profiles = ProfileRepositoryFake(profile)
    audit, outbox, unit = AuditSpy(), OutboxSpy(), UnitOfWorkSpy()

    result = _run(profiles, profile.user_id, True, audit=audit, outbox=outbox, unit_of_work=unit)

    assert result.is_commercial is True
    assert (profiles.commercial_writes, profiles.commercial_clears) == ([], [])
    assert (audit.actions, outbox.events) == ([], [])
    assert (unit.commits, unit.rollbacks) == (0, 1)


def test_a_staff_row_or_an_unknown_user_has_no_badge() -> None:
    staff = make_app_profile()
    object.__setattr__(staff, "role", UserRole.MODERATOR)
    profiles = ProfileRepositoryFake(staff)

    with pytest.raises(UserNotFoundError):
        _run(profiles, staff.user_id, True)
    with pytest.raises(UserNotFoundError):
        _run(ProfileRepositoryFake(), staff.user_id, True)


def test_a_failing_audit_rolls_the_change_back() -> None:
    profile = make_app_profile()
    unit = UnitOfWorkSpy()

    class _FailingAudit(AuditSpy):
        async def record_action(self, session: Any, entry: Any) -> Any:
            raise RuntimeError("audit down")

    with pytest.raises(RuntimeError, match="audit down"):
        _run(
            ProfileRepositoryFake(profile),
            profile.user_id,
            True,
            audit=_FailingAudit(),
            unit_of_work=unit,
        )

    assert (unit.commits, unit.rollbacks) == (0, 1)
