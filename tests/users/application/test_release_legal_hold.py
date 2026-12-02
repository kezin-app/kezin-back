import asyncio
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.authorization.enums import StaffRole
from app.modules.users.application.dto import AdminLegalHoldDto
from app.modules.users.application.use_cases.release_legal_hold import ReleaseLegalHoldUseCase
from app.modules.users.domain.entities import StaffRef
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import (
    AdminLegalHoldAlreadyReleasedError,
    AdminLegalHoldNotFoundError,
)
from tests.users.admin_fakes import (
    DB_SESSION,
    NOW,
    AdminUserRepositoryFake,
    AuditSpy,
    LegalHoldRepositoryFake,
    audit_context,
    make_hold,
    principal,
)
from tests.users.fakes import OutboxSpy, UnitOfWorkSpy


def _release(
    holds: LegalHoldRepositoryFake,
    user_id: UUID,
    hold_id: UUID,
    *,
    placed_by: UUID | None = None,
    audit: AuditSpy | None = None,
    outbox: OutboxSpy | None = None,
    unit: UnitOfWorkSpy | None = None,
) -> AdminLegalHoldDto:
    staff = principal(StaffRole.ADMIN)
    refs = {staff.user_id: StaffRef(staff.user_id, "Anna", UserRole.ADMIN)}
    if placed_by is not None:
        refs[placed_by] = StaffRef(placed_by, "Mira", UserRole.MODERATOR)
    use_case = ReleaseLegalHoldUseCase(
        cast(Any, holds),
        cast(Any, AdminUserRepositoryFake(staff=refs)),
        cast(Any, outbox or OutboxSpy()),
        audit_context(audit or AuditSpy()),
        DB_SESSION,
        cast(Any, unit or UnitOfWorkSpy()),
        clock=lambda: NOW,
    )
    return asyncio.run(use_case.execute(staff, user_id, hold_id, "Matter closed by letter 5"))


def test_a_release_ends_the_hold_requests_the_job_and_audits_the_reason() -> None:
    user_id, placer = uuid4(), uuid4()
    hold = make_hold(user_id, placed_by=placer)
    holds = LegalHoldRepositoryFake({hold.id: hold})
    audit, outbox, unit = AuditSpy(), OutboxSpy(), UnitOfWorkSpy()

    result = _release(
        holds, user_id, hold.id, placed_by=placer, audit=audit, outbox=outbox, unit=unit
    )

    assert result.released_at == NOW
    assert result.released_by is not None and result.released_by.display_name == "Anna"
    assert result.placed_by.display_name == "Mira"
    assert [(h, when) for h, _, when in holds.released] == [(hold.id, NOW)]
    [request] = outbox.job_requests
    assert request.job_name == "users.release_held_scopes"
    assert request.queueing_lock == f"users.release_held_scopes:{hold.id}"
    [entry] = audit.actions
    assert (entry.action, entry.object_id, entry.reason) == (
        "users.legal_hold.released",
        user_id,
        "Matter closed by letter 5",
    )
    assert entry.details == {"hold_id": str(hold.id)}
    assert (unit.commits, unit.rollbacks) == (1, 0)


def test_a_released_hold_is_a_conflict_and_writes_nothing() -> None:
    user_id = uuid4()
    hold = make_hold(user_id, released=True)
    holds = LegalHoldRepositoryFake({hold.id: hold})
    outbox, unit = OutboxSpy(), UnitOfWorkSpy()

    with pytest.raises(AdminLegalHoldAlreadyReleasedError):
        _release(holds, user_id, hold.id, outbox=outbox, unit=unit)

    assert (holds.released, outbox.job_requests) == ([], [])
    assert (unit.commits, unit.rollbacks) == (0, 1)


def test_a_hold_the_user_does_not_have_is_not_found() -> None:
    hold = make_hold(uuid4())
    holds = LegalHoldRepositoryFake({hold.id: hold})

    with pytest.raises(AdminLegalHoldNotFoundError):
        _release(holds, uuid4(), hold.id)
    with pytest.raises(AdminLegalHoldNotFoundError):
        _release(holds, hold.user_id, uuid4())
