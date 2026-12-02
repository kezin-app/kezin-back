import asyncio
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.authorization.enums import StaffRole
from app.modules.users.application.dto import AdminAgeReviewDto
from app.modules.users.application.use_cases.decide_age_review import DecideAgeReviewUseCase
from app.modules.users.domain.entities import StaffRef
from app.modules.users.domain.enums import AgeReviewStatus, UserRole
from app.modules.users.domain.exceptions import (
    AdminAgeReviewAlreadyDecidedError,
    AdminAgeReviewNotFoundError,
)
from tests.users.admin_fakes import (
    DB_SESSION,
    NOW,
    AdminAgeReviewRepositoryFake,
    AdminUserRepositoryFake,
    AuditSpy,
    audit_context,
    make_age_review,
    principal,
)
from tests.users.fakes import UnitOfWorkSpy


def _decide(
    reviews: AdminAgeReviewRepositoryFake,
    review_id: UUID,
    decision: AgeReviewStatus,
    *,
    audit: AuditSpy | None = None,
    unit: UnitOfWorkSpy | None = None,
) -> AdminAgeReviewDto:
    staff = principal(StaffRole.MODERATOR)
    users = AdminUserRepositoryFake(
        staff={staff.user_id: StaffRef(staff.user_id, "Mira", UserRole.MODERATOR)}
    )
    use_case = DecideAgeReviewUseCase(
        cast(Any, reviews),
        cast(Any, users),
        audit_context(audit or AuditSpy()),
        DB_SESSION,
        cast(Any, unit or UnitOfWorkSpy()),
        clock=lambda: NOW,
    )
    return asyncio.run(use_case.execute(staff, review_id, decision, "Documents checked"))


def test_a_refusal_keeps_the_flag_and_is_audited_with_the_note() -> None:
    review = make_age_review()
    reviews = AdminAgeReviewRepositoryFake({review.id: review})
    audit, unit = AuditSpy(), UnitOfWorkSpy()

    result = _decide(reviews, review.id, AgeReviewStatus.REFUSED, audit=audit, unit=unit)

    assert (result.status, result.decided_at, result.decision_note) == (
        AgeReviewStatus.REFUSED,
        NOW,
        "Documents checked",
    )
    assert result.decided_by is not None and result.decided_by.display_name == "Mira"
    assert result.flagged_until == review.flagged_until
    assert reviews.ended_flags == []
    [entry] = audit.actions
    assert (entry.action, entry.object_type, entry.object_id, entry.reason) == (
        "users.age_review.decided",
        "age_review",
        review.id,
        "Documents checked",
    )
    assert entry.details == {"decision": "refused"}
    assert (unit.commits, unit.rollbacks) == (1, 0)


def test_allowing_ends_the_flag_at_the_decision_time() -> None:
    review = make_age_review()
    reviews = AdminAgeReviewRepositoryFake({review.id: review})

    result = _decide(reviews, review.id, AgeReviewStatus.ALLOWED)

    assert reviews.ended_flags == [(review.flag_id, NOW)]
    assert result.flagged_until == NOW


@pytest.mark.parametrize("status", [AgeReviewStatus.REFUSED, AgeReviewStatus.ALLOWED])
def test_a_second_decision_is_refused_and_writes_nothing(status: AgeReviewStatus) -> None:
    review = make_age_review(status)
    reviews = AdminAgeReviewRepositoryFake({review.id: review})
    audit, unit = AuditSpy(), UnitOfWorkSpy()

    with pytest.raises(AdminAgeReviewAlreadyDecidedError):
        _decide(reviews, review.id, AgeReviewStatus.ALLOWED, audit=audit, unit=unit)

    assert (reviews.ended_flags, audit.actions) == ([], [])
    assert (unit.commits, unit.rollbacks) == (0, 1)


def test_an_unknown_review_is_not_found() -> None:
    with pytest.raises(AdminAgeReviewNotFoundError):
        _decide(AdminAgeReviewRepositoryFake(), uuid4(), AgeReviewStatus.REFUSED)
